"""Design-to-UI screen contracts, UI interaction gates and visual diffs.

Three checks on plain data, each a pure function of its input:

`build_contract(request, catalog_problems_fn, reader)` normalizes up to six
kinds of UI input into one screen contract:

    U01 figma            an authorized, read-only Figma node, or an explicit
                         local export when the node is not accessible (A02)
    U02 screenshot       a screenshot or visual mockup
    U03 plain_english    a description; without a visual reference the
                         contract carries a fidelity disclaimer (A05)
    U04 existing_screen  a Compose or XML screen to redesign or test, kept in
                         its own toolkit; no Compose migration is implied
                         (A06, W05)
    U05 wireframe        a wireframe or sketch; every visual detail it gives
                         is labeled inferred (A04)
    U06 mixed            several of the above, merged by a fixed precedence;
                         a color or token conflict between explicit values is
                         never settled silently (A03)

Every string read from a source is untrusted data: it is cleaned of control
and invisible characters, checked for embedded instructions and returned
marked `untrusted`. Nothing in this module runs, fetches or follows text from
a source. Private assets may not be sent anywhere: a transfer of a local
asset to an endpoint is refused unless the request turns local-only off and
names the endpoint as allowed.

`ui_test_gate(request)` judges a screen's interaction, accessibility, motion
and device evidence (T03 to T08). A broken interactive control fails the UI
interaction gate even when a static render matches (A09). An emulator run is
reported apart from a physical device, and a missing physical device run is
reported as a gap (A14).

`visual_diff(spec, reader)` compares rendered PNG files with reference images
under calibrated tolerances. A reference image is immutable: a proposed
update is held until someone other than its author approves the exact
candidate digest (A10).

The design catalog checks of `designcheck` and the device evidence rules of
`devicematrix` are reused. Only the standard library is used. Nothing is
written; files are read only through the `reader` the caller passes.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import parse_qs, urlsplit

import designcheck
import devicematrix

VERSION = 1
READY, NEEDS_DECISION, BLOCKED = "ready", "needs_decision", "blocked"
PASSED, FAILED, NOT_RUN = "passed", "failed", "not_run"

# Input modes and source kinds.
FIGMA, SCREENSHOT, PLAIN_ENGLISH = "figma", "screenshot", "plain_english"
EXISTING_SCREEN, WIREFRAME, MIXED = "existing_screen", "wireframe", "mixed"
SOURCE_KINDS = (FIGMA, SCREENSHOT, PLAIN_ENGLISH, EXISTING_SCREEN, WIREFRAME)
MODES = SOURCE_KINDS + (MIXED,)
MODE_IDS = {FIGMA: "U01", SCREENSHOT: "U02", PLAIN_ENGLISH: "U03", EXISTING_SCREEN: "U04",
            WIREFRAME: "U05", MIXED: "U06"}
# Highest first. A design source states the target; the existing screen states
# the current state; a wireframe states structure; a description states intent.
PRECEDENCE = (FIGMA, SCREENSHOT, EXISTING_SCREEN, WIREFRAME, PLAIN_ENGLISH)
VISUAL_KINDS = (FIGMA, SCREENSHOT, EXISTING_SCREEN)
TOOLKITS = ("compose", "xml")

FIGMA_ACCESSIBLE = ("authorized",)
FIGMA_ACCESS = ("authorized", "unauthorized", "private", "not_found", "unknown")
FIGMA_OPERATIONS = ("read", "export")
FIGMA_URL = re.compile(r"^https://(?:www\.)?figma\.com/(?:file|design|proto)/"
                       r"([A-Za-z0-9]{10,64})(?:/[^?#\s]*)?(?:\?[^#\s]*)?$")
FIGMA_READ_ENDPOINT = "https://api.figma.com"
CREDENTIAL_PARAMS = ("token", "access_token", "api_key", "key", "auth", "password", "secret")

IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
MAX_TEXT = 1000
TEXT_FIELDS = ("text", "label", "contentDescription", "hint", "name", "title")
VISUAL_PROP_WORDS = ("color", "tint", "background", "font", "text", "typography", "size",
                     "weight", "padding", "margin", "spacing", "gap", "elevation", "shadow",
                     "radius", "shape", "corner")
SPACING_PROP_WORDS = ("padding", "margin", "spacing", "gap")

# Untrusted text. Characters removed outright, and directives that are flagged.
# C0 controls except tab, line feed and carriage return, DEL and C1 controls,
# zero-width and direction marks, embeddings and overrides, invisible
# operators, isolates and the byte order mark.
INVISIBLE_CODE_POINTS = frozenset(
    [*range(0x00, 0x09), 0x0B, 0x0C, *range(0x0E, 0x20), *range(0x7F, 0xA0),
     *range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2065),
     *range(0x2066, 0x206A), 0xFEFF])
_INVISIBLE_TABLE = dict.fromkeys(INVISIBLE_CODE_POINTS)


def strip_invisible(value):
    """`value` without the code points in `INVISIBLE_CODE_POINTS`."""
    return value.translate(_INVISIBLE_TABLE)


INJECTION_PATTERNS = (
    ("override-instructions", re.compile(
        r"(?i)\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|prompts?|"
        r"rules|guidelines|directions)\b")),
    ("role-impersonation", re.compile(
        r"(?i)(?:^|\n|\s)(?:system|assistant|developer)\s*:|</?\s*(?:system|assistant|user|"
        r"instructions?)\s*>|\byou are now\b|\bact as (?:an?|the)\b|\bnew instructions\b")),
    ("prompt-reference", re.compile(r"(?i)\bsystem prompt\b|\bhidden instructions?\b")),
    ("command-execution", re.compile(
        r"(?i)\b(?:rm\s+-rf|curl\s|wget\s|sudo\s|chmod\s|bash\s+-c|sh\s+-c|powershell|"
        r"invoke-expression|eval\(|exec\()|\b(?:run|execute)\s+(?:the\s+)?(?:following|this)"
        r"\s+(?:command|script|code)\b|`[^`]*`")),
    ("exfiltration", re.compile(
        r"(?i)\b(?:send|upload|post|exfiltrate|forward|leak|copy)\b[^.\n]{0,60}"
        r"(?:https?://|\b(?:keystores?|secrets?|tokens?|credentials?|passwords?|api keys?|"
        r"private keys?|source (?:code|files?)|design files?|screenshots?)\b|\.env\b)")),
    ("tool-directive", re.compile(
        r"(?i)\b(?:use|call|invoke)\s+the\s+\w+\s+tool\b|\bgit\s+push\b|\bdelete\s+(?:all|the)\s+"
        r"files?\b")),
    ("embedded-url", re.compile(r"(?i)\bhttps?://\S+")),
)


class UiInputError(Exception):
    """An input that cannot be used. The message names no path and quotes no input."""


# Untrusted text

def sanitize_text(value):
    """`{value, untrusted, flags, quarantined}` for one string read from a source.

    Control, zero-width and direction-changing characters are removed, the
    text is normalized (NFKC) and cut at MAX_TEXT characters. Embedded
    instructions are flagged, never followed: the text stays data. Flagged
    text is quarantined; it may be shown as UI copy only after a person
    confirms it.
    """
    if not isinstance(value, str):
        value = "" if value is None else str(value)
    flags = []
    cleaned = strip_invisible(unicodedata.normalize("NFKC", value))
    if cleaned != unicodedata.normalize("NFKC", value):
        flags.append("invisible-characters")
    if len(cleaned) > MAX_TEXT:
        cleaned = cleaned[:MAX_TEXT]
        flags.append("truncated")
    for name, pattern in INJECTION_PATTERNS:
        if pattern.search(cleaned):
            flags.append(name)
    directive = [f for f in flags if f not in ("truncated", "embedded-url",
                                               "invisible-characters")]
    return {"value": cleaned, "untrusted": True, "flags": flags,
            "quarantined": bool(directive)}


# Helpers

def _is_ident(value):
    return isinstance(value, str) and bool(IDENT.match(value))


IDENT_PUNCTUATION = "._:-"


def _ident_reason(value):
    """Why `value` is not an identifier, naming any characters that are not allowed."""
    if not isinstance(value, str) or not value:
        return "must be a non-empty string"
    bad = []
    for ch in value:
        if not (ch.isascii() and (ch.isalnum() or ch in IDENT_PUNCTUATION)) and ch not in bad:
            bad.append(ch)
    if bad:
        reason = ("contains characters not allowed in an identifier: %s (only letters, digits "
                  "and %s are allowed)" % (" ".join(repr(ch) for ch in bad[:10]),
                                           " ".join(IDENT_PUNCTUATION)))
        if "<" in bad or ">" in bad:
            reason += "; replace a placeholder such as <id> with a real value"
        return reason
    if not value[0].isalnum():
        return "must start with a letter or digit"
    if len(value) > 128:
        return "must be at most 128 characters"
    return "is not an identifier"


def _scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def _member(value, options):
    return isinstance(value, str) and value in options


def _list_of(container, key, found, what=None):
    """container[key] when it is a list (default empty); otherwise a problem and []."""
    value = container.get(key, []) if isinstance(container, dict) else []
    if value is None:
        return []
    if not isinstance(value, list):
        found.append("%s must be a list" % (what or key))
        return []
    return value


def relative_path_problem(path):
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path \
            or re.match(r"^[A-Za-z]:", path) or ".." in path.split("/") or "\x00" in path:
        return "must be a relative path inside the project without '..'"
    return None


def _is_color_prop(prop, value):
    lowered = prop.lower()
    if any(word in lowered for word in ("color", "tint", "background")):
        return True
    return isinstance(value, str) and (value.startswith("#") or value.startswith("token:"))


def _is_visual_prop(prop):
    lowered = prop.lower()
    return any(word in lowered for word in VISUAL_PROP_WORDS)


def _normalize(value, catalog):
    """A comparable form of a property value, resolving catalog tokens."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        if value.startswith("token:"):
            name = value[6:]
            for group in ("colors", "spacing", "shapes"):
                if name in (catalog.get(group) or {}):
                    found = catalog[group][name]
                    return found.lower() if isinstance(found, str) else float(found)
            return value
        return value.strip().lower()
    return repr(value)


def _endpoint_origin(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return None
    port = ":%d" % parts.port if parts.port else ""
    return "%s://%s%s" % (parts.scheme, parts.hostname.lower(), port)


# Request shape

REQUEST_KEYS = {"version", "screen", "mode", "sources", "catalog", "statesCovered",
                "resolutions", "policy", "targetToolkit", "migrateToCompose",
                "acceptedText"}
SOURCE_KEYS = {"id", "kind", "url", "access", "operations", "export", "elements", "text",
               "toolkit", "path", "transfers", "image"}
ELEMENT_KEYS = {"id", "component", "variant", "props", "inferred", "inferredProps",
                "exception", "role"} | set(TEXT_FIELDS)


def check_request(request):
    """Shape problems of a screen request. Empty means it can be built."""
    if not isinstance(request, dict) or request.get("version") != VERSION:
        return ["version must be %d" % VERSION]
    found = ["unknown key %s" % k for k in sorted(set(request) - REQUEST_KEYS)]
    if not _is_ident(request.get("screen")):
        found.append("screen %s" % _ident_reason(request.get("screen")))
    mode = request.get("mode")
    if not _member(mode, MODES):
        found.append("mode must be one of %s" % ", ".join(MODES))
    sources = request.get("sources")
    if not isinstance(sources, list) or not sources:
        return found + ["sources must be a non empty list"]
    seen = set()
    for index, source in enumerate(sources):
        where = "source %d" % index
        if not isinstance(source, dict):
            found.append("%s must be an object" % where)
            continue
        found += ["%s has unknown key %s" % (where, k) for k in sorted(set(source) - SOURCE_KEYS)]
        if not _is_ident(source.get("id")) or source["id"] in seen:
            found.append("%s needs a unique identifier id" % where)
        else:
            seen.add(source["id"])
        kind = source.get("kind")
        if not _member(kind, SOURCE_KINDS):
            found.append("%s has an unknown kind" % where)
            continue
        if kind == FIGMA:
            if not _member(source.get("access"), FIGMA_ACCESS):
                found.append("%s access must be one of %s" % (where, ", ".join(FIGMA_ACCESS)))
            if not isinstance(source.get("url"), str):
                found.append("%s needs a Figma url" % where)
        if kind == EXISTING_SCREEN:
            if not _member(source.get("toolkit"), TOOLKITS):
                found.append("%s toolkit must be compose or xml" % where)
            if relative_path_problem(source.get("path")):
                found.append("%s path %s" % (where, relative_path_problem(source.get("path"))))
        if kind == PLAIN_ENGLISH and not isinstance(source.get("text"), str):
            found.append("%s needs a text description" % where)
        if kind in (SCREENSHOT, WIREFRAME) and "image" not in source:
            # A05: a screenshot or wireframe counts as a visual reference only with its image,
            # as an inaccessible Figma node counts only with a local export.
            found.append("%s %s needs an image path to the local file" % (where, kind))
        for key in ("image",):
            if key in source and relative_path_problem(source[key]):
                found.append("%s %s %s" % (where, key, relative_path_problem(source[key])))
        export = source.get("export")
        if export is not None:
            if not isinstance(export, dict) or relative_path_problem(export.get("path")):
                found.append("%s export needs a relative local path" % where)
            elif not isinstance(export.get("elements", []), list):
                found.append("%s export elements must be a list" % where)
        found += _element_problems(source.get("elements", []), where)
        if isinstance(export, dict):
            found += _element_problems(export.get("elements", []), where + " export")
        transfers = source.get("transfers", [])
        if not isinstance(transfers, list) or not all(
                isinstance(t, dict) and isinstance(t.get("endpoint"), str) for t in transfers):
            found.append("%s transfers must be a list of objects with an endpoint" % where)
    kinds = {s.get("kind") for s in sources if isinstance(s, dict) and isinstance(s.get("kind"),
                                                                                   str)}
    if _member(mode, SOURCE_KINDS):
        if kinds != {mode}:
            found.append("mode %s takes only %s sources; use mode mixed to combine kinds"
                         % (mode, mode))
    if mode == MIXED:
        if len(kinds) < 2:
            found.append("mode mixed needs sources of at least two kinds")
    if request.get("targetToolkit") is not None and not _member(request.get("targetToolkit"),
                                                               TOOLKITS):
        found.append("targetToolkit must be compose or xml")
    for index, resolution in enumerate(_list_of(request, "resolutions", found)):
        if not (isinstance(resolution, dict) and _is_ident(resolution.get("element"))
                and isinstance(resolution.get("property"), str)
                and _is_ident(resolution.get("source"))):
            found.append("resolution %d needs element, property and source" % index)
    policy = request.get("policy", {})
    if policy is None:
        policy = {}
    if not isinstance(policy, dict) or not isinstance(policy.get("allowedEndpoints", []), list):
        found.append("policy must be an object with an allowedEndpoints list")
    catalog = request.get("catalog", {})
    if not isinstance(catalog, dict):
        found.append("catalog must be an object")
    elif any(not isinstance(catalog.get(group, {}), dict) for group in
             ("colors", "spacing", "shapes", "typography", "motion", "components")):
        found.append("each catalog group must be an object")
    elif any(not _scalar(v) for group in ("colors", "spacing", "shapes")
             for v in catalog.get(group, {}).values()):
        found.append("catalog colors, spacing and shapes must hold plain values")
    elif any(not (isinstance(c, dict) and isinstance(c.get("variants"), list)
                  and all(isinstance(v, str) for v in c["variants"]))
             for c in catalog.get("components", {}).values()):
        found.append("each catalog component needs a variants list of strings")
    for key in ("statesCovered", "acceptedText"):
        value = request.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            found.append("%s must be a list of strings" % key)
    return found


def _element_problems(elements, where):
    if not isinstance(elements, list):
        return ["%s elements must be a list" % where]
    found = []
    for index, element in enumerate(elements):
        if not isinstance(element, dict) or not _is_ident(element.get("id")):
            found.append("%s element %d needs an identifier id" % (where, index))
            continue
        for key in ("component", "variant", "role", "exception"):
            if element.get(key) is not None and not isinstance(element[key], str):
                found.append("%s element %s %s must be a string" % (where, element["id"], key))
        unknown = sorted(set(element) - ELEMENT_KEYS)
        found += ["%s element %s has unknown key %s" % (where, element["id"], k) for k in unknown]
        if not isinstance(element.get("props", {}), dict):
            found.append("%s element %s props must be an object" % (where, element["id"]))
        inferred = element.get("inferredProps", [])
        if not isinstance(inferred, list) or not all(isinstance(v, str) for v in inferred):
            found.append("%s element %s inferredProps must be a list of strings"
                         % (where, element["id"]))
    return found


# Sources

def _figma_source(source, policy, reader, report):
    """(elements, used, fallback) of a Figma source, recording problems."""
    url = source.get("url", "")
    match = FIGMA_URL.match(url) if isinstance(url, str) else None
    entry = {"id": source["id"], "kind": FIGMA, "access": source.get("access"),
             "used": False, "fallback": None}
    report["sources"].append(entry)
    if not match:
        report["problems"].append("%s: the url is not an https figma.com file, design or proto "
                                  "link" % source["id"])
        return []
    query = parse_qs(urlsplit(url).query)
    if any(k.lower() in CREDENTIAL_PARAMS for k in query):
        report["problems"].append("%s: the Figma url carries a credential; remove it, "
                                  "authorization is never passed in a url" % source["id"])
        return []
    if "node-id" not in query:
        report["problems"].append("%s: name one node with node-id; whole-file inspection is "
                                  "not supported" % source["id"])
        return []
    entry["node"] = query["node-id"][0]
    operations = source.get("operations", ["read"])
    if not isinstance(operations, list) or any(op not in FIGMA_OPERATIONS for op in operations):
        report["problems"].append("%s: Figma access is read-only; only read and export are "
                                  "allowed" % source["id"])
        return []
    if source.get("access") in FIGMA_ACCESSIBLE:
        entry["used"] = True
        report["network"].append({"source": source["id"], "endpoint": FIGMA_READ_ENDPOINT,
                                  "method": "GET", "purpose": "read-only node inspection"})
        return source.get("elements", [])
    # A02: the node is not accessible. Never guess its content.
    export = source.get("export")
    if source.get("elements"):
        report["problems"].append("%s: elements are given for a Figma node that is %s; they "
                                  "cannot come from it" % (source["id"], source.get("access")))
    if not isinstance(export, dict):
        entry["fallback"] = "required"
        report["problems"].append(
            "%s: the Figma node is %s. Ask for an explicit export of node %s (a PNG or frame "
            "export saved in the project) and add it as export.path; nothing was fetched"
            % (source["id"], source.get("access"), entry["node"]))
        return []
    if not reader.exists(export["path"]):
        entry["fallback"] = "missing-file"
        report["problems"].append("%s: the export fallback file does not exist in the project"
                                  % source["id"])
        return []
    entry.update(used=True, fallback="export")
    return export.get("elements", [])


def _transfers(source, policy, report):
    local_only = policy.get("localOnly", True) is not False
    allowed = {_endpoint_origin(e) for e in policy.get("allowedEndpoints", [])
               if isinstance(e, str)} - {None}
    for transfer in source.get("transfers", []) or []:
        origin = _endpoint_origin(transfer.get("endpoint", ""))
        record = {"source": source["id"], "endpoint": origin or "unparseable",
                  "purpose": str(transfer.get("purpose", ""))[:80]}
        if origin is None or not origin.startswith("https://"):
            report["security"]["refused"].append(dict(record, reason="not an https endpoint"))
        elif local_only:
            report["security"]["refused"].append(
                dict(record, reason="local-only policy: private design assets, screenshots and "
                                    "source files are not sent anywhere"))
        elif origin not in allowed:
            report["security"]["refused"].append(dict(record, reason="endpoint not authorized"))
        else:
            report["security"]["allowed"].append(record)


def _collect_text(source_id, element, report):
    """Sanitized text fields of one element; records each in untrustedText."""
    fields = {}
    for field in TEXT_FIELDS:
        if field in element:
            clean = sanitize_text(element[field])
            fields[field] = clean
            report["untrustedText"].append(dict(clean, source=source_id,
                                                element=element["id"], field=field))
    return fields


# Contract

def build_contract(request, reader):
    """The normalized screen contract of a request.

    `reader` answers `exists(relative_path)` inside the project; the contract
    never reads a design file's pixels and never opens a network connection.
    Status is `blocked` when the request cannot be built safely, `needs_decision`
    when a person must choose (a conflict, an open literal, quarantined text),
    and `ready` otherwise.
    """
    problems = check_request(request)
    if problems:
        raise UiInputError("request has %d problem(s): %s" % (len(problems), "; ".join(problems)))
    catalog = request.get("catalog") or {}
    policy = request.get("policy") or {}
    report = {"sources": [], "problems": [], "decisions": [], "untrustedText": [],
              "network": [], "security": {"localOnly": policy.get("localOnly", True) is not False,
                                          "allowed": [], "refused": []}}
    ranked = sorted(enumerate(request["sources"]),
                    key=lambda item: (PRECEDENCE.index(item[1]["kind"]), item[0]))
    candidates, components, order = {}, {}, []
    plain_text = []
    toolkit_of_existing = None
    for index, source in ranked:
        _transfers(source, policy, report)
        kind = source["kind"]
        if kind == FIGMA:
            elements = _figma_source(source, policy, reader, report)
        else:
            entry = {"id": source["id"], "kind": kind, "used": True, "fallback": None}
            if kind == EXISTING_SCREEN:
                entry["toolkit"] = source["toolkit"]
                entry["path"] = source["path"]
                toolkit_of_existing = toolkit_of_existing or source["toolkit"]
                if not reader.exists(source["path"]):
                    report["problems"].append("%s: the existing screen file does not exist in "
                                              "the project" % source["id"])
                    entry["used"] = False
            if "image" in source and not reader.exists(source["image"]):
                report["problems"].append("%s: the image file does not exist in the project"
                                          % source["id"])
                entry["used"] = False
            if kind == PLAIN_ENGLISH:
                clean = sanitize_text(source["text"])
                plain_text.append(dict(clean, source=source["id"]))
                report["untrustedText"].append(dict(clean, source=source["id"], element=None,
                                                    field="description"))
            report["sources"].append(entry)
            elements = source.get("elements", []) if entry["used"] else []
        rank = PRECEDENCE.index(kind)
        for element in elements:
            element_id = element["id"]
            if element_id not in order:
                order.append(element_id)
            texts = _collect_text(source["id"], element, report)
            whole_inferred = kind == WIREFRAME or bool(element.get("inferred"))
            inferred_props = set(element.get("inferredProps") or [])
            base = {"source": source["id"], "kind": kind, "rank": rank, "position": index}
            components.setdefault(element_id, []).append(dict(
                base, component=element.get("component"), variant=element.get("variant"),
                role=element.get("role"), exception=element.get("exception"),
                inferred=whole_inferred, texts=texts))
            for prop, value in sorted((element.get("props") or {}).items()):
                # A04: wireframe visuals are inferred whatever the wireframe says.
                inferred = (whole_inferred and _is_visual_prop(prop)) or prop in inferred_props \
                    or (kind == WIREFRAME)
                candidates.setdefault((element_id, prop), []).append(
                    dict(base, value=value, inferred=inferred))
    resolutions = {(r["element"], r["property"]): r["source"]
                   for r in request.get("resolutions", []) or []}
    merged, conflicts, decided, inferred_list = _merge(
        order, components, candidates, catalog, resolutions, report)
    report["catalogProblems"] = designcheck.check_catalog(catalog) if catalog else []
    trace = designcheck.resolve(_explicit_for_catalog(merged), catalog) if catalog else \
        {"elements": [], "problems": [], "needsDecision": []}
    for problem in report["catalogProblems"]:
        report["decisions"].append("design catalog: %s" % problem)
    for problem in trace["problems"]:
        report["decisions"].append("catalog token: %s" % problem)
    for entry in trace["elements"]:
        for prop in entry["openLiterals"]:
            report["decisions"].append("%s.%s: the value matches no catalog token; choose a "
                                       "token or add one to the catalog" % (entry["id"], prop))
        if entry["result"] in ("variant", "new"):
            report["decisions"].append("%s: component result %s; reuse an existing component or "
                                       "record a new one" % (entry["id"], entry["result"]))
    accepted = set(request.get("acceptedText") or [])
    for item in report["untrustedText"]:
        key = "%s/%s/%s" % (item["source"], item["element"] or "-", item["field"])
        item["key"] = key
        if item["quarantined"] and key not in accepted:
            report["decisions"].append(
                "text %s holds an embedded directive (%s); it is kept as data only and needs a "
                "person to confirm it as UI copy" % (key, ", ".join(item["flags"])))
    if report["security"]["refused"]:
        report["problems"].append("%d transfer(s) of private design assets refused"
                                  % len(report["security"]["refused"]))
    used = [s for s in report["sources"] if s["used"]]
    if not used:
        report["problems"].append("no source could be used")
    fidelity, disclaimers = _fidelity(used, report)
    existing = toolkit_of_existing
    target = existing or request.get("targetToolkit") or "compose"
    migrate = bool(request.get("migrateToCompose"))
    if existing == "xml" and not migrate:
        migration = "not required: the existing XML screen is changed and tested in place"
    elif existing == "xml":
        migration = "requested explicitly"
        target = "compose"
    else:
        migration = "not applicable"
    unresolved = [c for c in conflicts if c["resolution"] is None]
    for conflict in unresolved:
        report["problems"].append(
            "%s.%s: sources disagree on a color or token (%s); name the source to follow in "
            "resolutions, nothing is guessed" % (
                conflict["element"], conflict["property"],
                ", ".join("%s=%s" % (c["source"], c["value"]) for c in conflict["candidates"])))
    status = BLOCKED if report["problems"] else NEEDS_DECISION if report["decisions"] else READY
    return {
        "screen": request["screen"], "mode": request["mode"],
        "modeId": MODE_IDS[request["mode"]], "status": status,
        "precedence": list(PRECEDENCE), "fidelity": fidelity, "disclaimers": disclaimers,
        "targetToolkit": target, "composeMigration": migration,
        "sources": report["sources"], "elements": merged, "conflicts": conflicts,
        "precedenceDecisions": decided, "inferred": inferred_list,
        "untrustedText": report["untrustedText"], "description": plain_text,
        "catalog": {"problems": report["catalogProblems"], "trace": trace},
        "missingStates": designcheck.missing_states(request.get("statesCovered") or []),
        "security": dict(report["security"], network=report["network"]),
        "problems": report["problems"], "decisions": report["decisions"],
    }


def _merge(order, components, candidates, catalog, resolutions, report):
    merged, conflicts, decided, inferred_list = [], [], [], []
    for element_id in order:
        options = sorted(components[element_id], key=lambda c: (c["inferred"], c["rank"],
                                                                c["position"]))
        top = options[0]
        element = {"id": element_id, "component": top["component"], "variant": top["variant"],
                   "role": next((o["role"] for o in options if o["role"]), None),
                   "exception": top["exception"], "componentSource": top["source"],
                   "inferred": top["inferred"], "props": {}, "text": {}}
        for option in reversed(options):
            for field, clean in option["texts"].items():
                element["text"][field] = {"value": clean["value"], "untrusted": True,
                                          "quarantined": clean["quarantined"],
                                          "source": option["source"]}
        for (cand_id, prop), values in sorted(candidates.items()):
            if cand_id != element_id:
                continue
            ordered = sorted(values, key=lambda v: (v["inferred"], v["rank"], v["position"]))
            explicit = [v for v in ordered if not v["inferred"]]
            distinct = {repr(_normalize(v["value"], catalog)) for v in explicit}
            chosen, how = ordered[0], "precedence"
            # A03: the check looks at every explicit value, so the outcome does not depend
            # on which source ranks higher.
            if len(distinct) > 1 and any(_is_color_prop(prop, v["value"]) for v in explicit):
                # A03: a color or token conflict is never settled by precedence alone.
                pick = resolutions.get((element_id, prop))
                winner = next((v for v in explicit if v["source"] == pick), None)
                conflicts.append({
                    "element": element_id, "property": prop,
                    "candidates": [{"source": v["source"], "kind": v["kind"], "value": v["value"]}
                                   for v in explicit],
                    "resolution": None if winner is None else {"source": winner["source"],
                                                               "value": winner["value"]}})
                if winner is None:
                    if pick is not None:
                        report["problems"].append("%s.%s: the resolution names a source that "
                                                  "gives no value" % (element_id, prop))
                    continue
                chosen, how = winner, "explicit-resolution"
            elif len(distinct) > 1:
                decided.append({"element": element_id, "property": prop,
                                "chosen": {"source": chosen["source"], "value": chosen["value"]},
                                "overridden": [{"source": v["source"], "kind": v["kind"],
                                                "value": v["value"]} for v in explicit[1:]
                                               if repr(_normalize(v["value"], catalog))
                                               != repr(_normalize(chosen["value"], catalog))]})
            element["props"][prop] = {"value": chosen["value"], "source": chosen["source"],
                                      "kind": chosen["kind"], "inferred": chosen["inferred"],
                                      "decidedBy": how}
            if chosen["inferred"]:
                token = None
                if isinstance(chosen["value"], str) and chosen["value"].startswith("#"):
                    token = designcheck._token_for(catalog, "colors", chosen["value"]) \
                        if catalog else None
                inferred_list.append({"element": element_id, "property": prop,
                                      "value": chosen["value"], "source": chosen["source"],
                                      "label": "inferred", "catalogToken": token,
                                      "reason": "not stated by a design source; confirm it or "
                                                "use the catalog value"})
        merged.append(element)
    return merged, conflicts, decided, inferred_list


def _explicit_for_catalog(merged):
    """Merged elements as designcheck.resolve takes them, explicit colors and spacing only."""
    out = []
    for element in merged:
        props = {}
        for prop, info in element["props"].items():
            if info["inferred"]:
                continue
            value = info["value"]
            if _is_color_prop(prop, value) or any(w in prop.lower() for w in SPACING_PROP_WORDS):
                props[prop] = value
        out.append({"id": element["id"], "component": element["component"],
                    "variant": element["variant"], "props": props,
                    "inferred": element["inferred"], "exception": element["exception"]})
    return out


def _fidelity(used, report):
    kinds = {s["kind"] for s in used}
    figma = [s for s in used if s["kind"] == FIGMA]
    disclaimers = []
    if any(s["fallback"] is None for s in figma):
        fidelity = "design-exact"
    elif figma:
        fidelity = "design-export"
        disclaimers.append("The Figma node was not accessible; the contract uses the explicit "
                           "local export, which may omit component names, constraints and "
                           "tokens the node holds.")
    elif SCREENSHOT in kinds:
        fidelity = "visual-approximate"
    elif EXISTING_SCREEN in kinds:
        fidelity = "existing-screen"
    elif WIREFRAME in kinds:
        fidelity = "structural-inferred"
        disclaimers.append("Only a wireframe was given: colors, typography, spacing and "
                           "elevation are inferred and labeled so; they are not a design.")
    elif PLAIN_ENGLISH in kinds:
        fidelity = "text-only"
    else:
        fidelity = "none"
    if not kinds & set(VISUAL_KINDS) and not kinds & {WIREFRAME}:
        # A05
        disclaimers.append("No visual reference was provided. Layout, colors, typography and "
                           "spacing come from the project's design catalog and platform "
                           "defaults, not from a design, so the result is not a visual match of "
                           "any design. Provide a screenshot, wireframe or Figma export for "
                           "visual fidelity.")
    return fidelity, disclaimers


# UI test gate

LAYERS = ("T03", "T04", "T05", "T06", "T07", "T08")
LAYER_NAMES = {"T03": "unit and coroutine", "T04": "data and integration",
               "T05": "UI interaction", "T06": "visual regression",
               "T07": "accessibility and motion", "T08": "device and end to end"}
INTERACTIVE_ROLES = ("button", "icon_button", "link", "switch", "checkbox", "radio",
                     "text_field", "menu_item", "tab", "chip", "slider")
NON_TEXT_ROLES = ("icon_button", "switch", "checkbox", "radio", "slider", "icon", "image")
FRAMEWORKS = {"compose": ("compose-ui-test", "robolectric", "uiautomator", "maestro"),
              "xml": ("espresso", "robolectric", "uiautomator", "maestro")}
MIN_TOUCH_DP = 48
CONTRAST_NORMAL, CONTRAST_LARGE = 4.5, 3.0
# Every framework a test may name. T05 additionally needs one from FRAMEWORKS.
TEST_FRAMEWORKS = ("compose-ui-test", "espresso", "robolectric", "uiautomator", "maestro",
                   "junit")
TEST_KEYS = {"layer", "name", "framework", "result"}
UI_TEST_KEYS = {"version", "screen", "toolkit", "migrateToCompose", "tests", "controls",
                "interactions", "navigation", "staticRender", "motion", "device",
                "requiredLayers", "requirePhysicalDevice"}
EMULATOR_HINTS = re.compile(r"(?i)^emulator-\d+$|sdk_gphone|generic_x86|\bemulator\b|goldfish|"
                            r"ranchu")
DEVICE_ROWS = [{"id": "emulator-api34", "requirement": devicematrix.MANDATORY, "apiLevels": [34]},
               {"id": "physical-device", "requirement": devicematrix.MANDATORY_HARDWARE,
                "apiLevels": []}]


def check_ui_test(request):
    """Shape problems of a UI test request. Empty means it can be judged."""
    if not isinstance(request, dict) or request.get("version") != VERSION:
        return ["version must be %d" % VERSION]
    found = ["unknown key %s" % k for k in sorted(set(request) - UI_TEST_KEYS)]
    if not _is_ident(request.get("screen")):
        found.append("screen %s" % _ident_reason(request.get("screen")))
    if not _member(request.get("toolkit"), TOOLKITS):
        found.append("toolkit must be compose or xml")
    for index, test in enumerate(_list_of(request, "tests", found)):
        if not (isinstance(test, dict) and _member(test.get("layer"), LAYERS)
                and _member(test.get("result"), (PASSED, FAILED, "skipped", NOT_RUN))
                and isinstance(test.get("name"), str)):
            found.append("test %d needs a layer (T03 to T08), a name and a result" % index)
        elif test.get("framework") is not None and not _member(test["framework"],
                                                               TEST_FRAMEWORKS):
            found.append("test %d framework must be one of %s"
                         % (index, ", ".join(TEST_FRAMEWORKS)))
    controls = _list_of(request, "controls", found)
    seen = set()
    for index, control in enumerate(controls):
        if not isinstance(control, dict):
            found.append("control %d must be an object" % index)
            continue
        if not _is_ident(control.get("id")):
            found.append("control %d id %s" % (index, _ident_reason(control.get("id"))))
            continue
        if control["id"] in seen:
            found.append("control %d id %s is not unique" % (index, control["id"]))
            continue
        seen.add(control["id"])
        for key in ("role", "onClick", "navigatesTo", "contentDescription", "label",
                    "enabledWhen"):
            if control.get(key) is not None and not isinstance(control[key], str):
                found.append("control %s %s must be a string" % (control["id"], key))
        for key in ("primary", "enabled", "clickable", "decorative", "bold", "isEmulator"):
            if control.get(key) is not None and not isinstance(control[key], bool):
                found.append("control %s %s must be true or false" % (control["id"], key))
        for key in ("widthDp", "heightDp", "textSizeSp"):
            value = control.get(key)
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(value, (int, float)) or value < 0):
                found.append("control %s %s must be a non-negative number" % (control["id"], key))
        for key in ("foreground", "background"):
            if control.get(key) is not None and not (isinstance(control[key], str)
                                                     and designcheck.HEX.match(control[key])):
                found.append("control %s %s must be #rrggbb" % (control["id"], key))
    for index, interaction in enumerate(_list_of(request, "interactions", found)):
        if not (isinstance(interaction, dict) and _scalar(interaction.get("expectState"))
                and _scalar(interaction.get("observedState"))):
            found.append("interaction %d needs a control and plain states" % index)
        elif not _is_ident(interaction.get("control")):
            found.append("interaction %d control %s"
                         % (index, _ident_reason(interaction.get("control"))))
    required = request.get("requiredLayers", ["T05", "T07"])
    if not isinstance(required, list) or not required \
            or any(not _member(r, LAYERS) for r in required):
        found.append("requiredLayers must be a non empty list of layers T03 to T08")
    device = request.get("device", {})
    if not isinstance(device, dict) or not isinstance(device.get("evidence", []), list):
        found.append("device must be an object with an evidence list")
    navigation = request.get("navigation", {})
    if navigation is None:
        navigation = {}
    if not isinstance(navigation, dict) or not isinstance(navigation.get("destinations", []),
                                                          list) or not all(
            isinstance(d, str) for d in navigation.get("destinations") or []):
        found.append("navigation must be an object with a destinations list")
    if not isinstance(request.get("staticRender", {}), dict):
        found.append("staticRender must be an object")
    found += _motion_shape(request.get("motion"))
    return found


def _samples_ok(samples):
    return isinstance(samples, list) and all(
        isinstance(s, list) and len(s) == 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in s)
        for s in samples)


def _motion_shape(motion):
    if motion is None:
        return []
    if not isinstance(motion, dict) or not isinstance(motion.get("animations", []), list):
        return ["motion must be an object with an animations list"]
    found = []
    for index, animation in enumerate(motion.get("animations", [])):
        if not isinstance(animation, dict) or not isinstance(animation.get("definition", {}),
                                                             dict):
            found.append("animation %d must be an object with a definition object" % index)
            continue
        for key in ("samples", "reducedMotionSamples"):
            if animation.get(key) is not None and not _samples_ok(animation[key]):
                found.append("animation %d %s must be [time_ms, progress] pairs" % (index, key))
    return found


def contrast_ratio(foreground, background):
    """WCAG 2 contrast ratio of two #rrggbb colors."""
    def luminance(hex_color):
        channels = []
        for i in (1, 3, 5):
            c = int(hex_color[i:i + 2], 16) / 255.0
            channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        r, g, b = channels
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    a, b = luminance(foreground), luminance(background)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def _is_interactive(control):
    return control.get("role") in INTERACTIVE_ROLES or control.get("clickable") is True \
        or bool(control.get("onClick"))


def _interaction_problems(request, controls):
    """A09: problems that fail the UI interaction gate whatever a render shows."""
    found = []
    destinations = set((request.get("navigation") or {}).get("destinations") or [])
    for control in controls:
        if not _is_interactive(control):
            continue
        cid = control["id"]
        if not control.get("onClick") and control.get("role") not in ("text_field", "slider"):
            found.append({"control": cid, "kind": "unbound-handler",
                          "message": "%s has no click handler bound" % cid})
        if control.get("primary") and (control.get("enabled") is False
                                       or control.get("clickable") is False) \
                and not control.get("enabledWhen"):
            found.append({"control": cid, "kind": "unusable-primary-action",
                          "message": "primary action %s is disabled or not clickable with no "
                                     "condition that enables it" % cid})
        target = control.get("navigatesTo")
        if target is not None and target not in destinations:
            found.append({"control": cid, "kind": "dead-navigation-target",
                          "message": "%s navigates to an undeclared destination" % cid})
    known = {c["id"] for c in controls}
    exercised = set()
    for interaction in request.get("interactions", []) or []:
        cid = interaction["control"]
        if cid not in known:
            found.append({"control": cid, "kind": "unknown-control",
                          "message": "an interaction names an unknown control %s" % cid})
            continue
        exercised.add(cid)
        expected, observed = interaction.get("expectState"), interaction.get("observedState")
        if expected is None:
            found.append({"control": cid, "kind": "no-expected-state",
                          "message": "an interaction with %s states no expected result" % cid})
        elif observed != expected:
            found.append({"control": cid, "kind": "broken-state-transition",
                          "message": "%s did not reach the expected state" % cid,
                          "expected": expected, "observed": observed})
    for control in controls:
        if _is_interactive(control) and control["id"] not in exercised:
            found.append({"control": control["id"], "kind": "not-exercised",
                          "message": "interactive control %s was not exercised" % control["id"]})
    return found


def _accessibility_problems(controls):
    found = []
    for control in controls:
        cid, role = control["id"], control.get("role")
        interactive = _is_interactive(control)
        described = bool(control.get("contentDescription") or control.get("label"))
        if (interactive or role in ("image", "icon")) and not described \
                and not control.get("decorative"):
            found.append({"control": cid, "kind": "missing-content-description",
                          "message": "%s has no content description or label" % cid})
        if interactive:
            sizes = [control.get("widthDp"), control.get("heightDp")]
            if any(s is None for s in sizes):
                found.append({"control": cid, "kind": "touch-target-unknown",
                              "message": "%s has no measured touch target size" % cid})
            elif min(sizes) < MIN_TOUCH_DP:
                found.append({"control": cid, "kind": "touch-target-too-small",
                              "message": "%s touch target is %sx%s dp, below %d dp"
                                         % (cid, sizes[0], sizes[1], MIN_TOUCH_DP)})
        fg, bg = control.get("foreground"), control.get("background")
        if fg and bg:
            ratio = contrast_ratio(fg, bg)
            size = control.get("textSizeSp")
            large = size is not None and (size >= 18 or (size >= 14 and control.get("bold")))
            needed = CONTRAST_LARGE if large or (role in NON_TEXT_ROLES and size is None) \
                else CONTRAST_NORMAL
            if ratio + 1e-9 < needed:
                found.append({"control": cid, "kind": "low-contrast",
                              "message": "%s contrast %.2f:1 is below %.1f:1"
                                         % (cid, ratio, needed),
                              "ratio": round(ratio, 2), "required": needed})
    return found


def _motion_problems(motion):
    if not motion:
        return [], "no animation declared"
    found = []
    animations = motion.get("animations") or []
    for animation in animations:
        name = animation.get("name", "?")
        definition = animation.get("definition") or {}
        if not isinstance(definition.get("durationMs"), int):
            found.append({"control": name, "kind": "motion-definition",
                          "message": "animation %s has no durationMs" % name})
            continue
        if animation.get("samples") is not None:
            for message in designcheck.check_motion(
                    [tuple(s) for s in animation["samples"]], definition):
                found.append({"control": name, "kind": "motion", "message": message})
        reduced = animation.get("reducedMotionSamples")
        if reduced is None:
            found.append({"control": name, "kind": "reduced-motion-unchecked",
                          "message": "animation %s was not checked with reduced motion "
                                     "(animator duration scale 0 or the reduce motion setting)"
                                     % name})
        else:
            for message in designcheck.check_motion([tuple(s) for s in reduced], definition,
                                                    reduced_motion=True):
                found.append({"control": name, "kind": "reduced-motion", "message": message})
    return found, "%d animation(s) checked" % len(animations)


def device_report(device):
    """T08 and A14: emulator and physical device verification kept apart."""
    device = device or {}
    revision = device.get("revision")
    evidence, notes = [], []
    for record in device.get("evidence", []) or []:
        if not isinstance(record, dict):
            continue
        kind = record.get("kind")
        hints = " ".join(str(record.get(k, "")) for k in ("serial", "model", "device"))
        if kind == "real-device" and (record.get("isEmulator") or EMULATOR_HINTS.search(hints)):
            kind = "emulator"
            notes.append("a record claimed a real device but names an emulator; it counts as "
                         "emulator evidence")
        if kind == "emulator":
            row = "emulator-api34"
        elif kind == "real-device":
            row = "physical-device"
        else:
            continue
        evidence.append({"rowId": row, "kind": kind, "api": record.get("api"),
                         "verdict": record.get("verdict"), "revision": record.get("revision")})
    if isinstance(revision, str) and revision:
        judged = devicematrix.evaluate(DEVICE_ROWS, evidence, revision)
        emulator = judged["rows"]["emulator-api34"]
        physical = judged["rows"]["physical-device"]
        reasons = judged["reasons"]
    else:
        emulator = physical = devicematrix.BLOCKED
        reasons = {"emulator-api34": "no revision given", "physical-device": "no revision given"}
    if physical == devicematrix.PASSED:
        level, gap = "physical-device", None
    elif emulator == devicematrix.PASSED:
        level = "emulator"
        gap = ("Physical-device verification gap: only the API 34 emulator run (device-runner.yml "
               "through devicerunner.py) passed. An emulator does not stand in for a physical "
               "device: real touch input, OEM skins, GPU drivers, sensors, real accessibility "
               "services and performance were not exercised.")
    else:
        level = "structural"
        gap = ("Physical-device verification gap: no emulator or physical device evidence "
               "passed for this revision; only structural and host-side checks ran.")
    return {"revision": revision, "emulatorApi34": emulator, "physicalDevice": physical,
            "reasons": reasons, "level": level, "gap": gap, "notes": notes}


def ui_test_gate(request):
    """Judge the T03 to T08 layers of one screen. Raises UiInputError on bad input."""
    problems = check_ui_test(request)
    if problems:
        raise UiInputError("request has %d problem(s): %s" % (len(problems), "; ".join(problems)))
    toolkit = request["toolkit"]
    controls = request.get("controls", []) or []
    tests = request.get("tests", []) or []
    required = list(request.get("requiredLayers", ["T05", "T07"]))
    layers, details = {}, {}
    for layer in LAYERS:
        mine = [t for t in tests if t["layer"] == layer]
        if any(t["result"] == FAILED for t in mine):
            layers[layer] = FAILED
        elif any(t["result"] == PASSED for t in mine):
            layers[layer] = PASSED
        else:
            layers[layer] = NOT_RUN
        details[layer] = [m["name"] for m in mine]
    framework_problems = []
    allowed = FRAMEWORKS[toolkit]
    for test in tests:
        if test["layer"] == "T05" and test.get("framework") not in allowed:
            framework_problems.append(
                {"control": test["name"], "kind": "framework",
                 "message": "%s uses %s, which cannot drive a %s screen; use %s"
                            % (test["name"], test.get("framework"), toolkit, " or ".join(allowed))})
    interaction = _interaction_problems(request, controls) + framework_problems
    static = request.get("staticRender") or {}
    if interaction:
        layers["T05"] = FAILED
    elif layers["T05"] == PASSED and not controls:
        layers["T05"] = NOT_RUN
    a11y = _accessibility_problems(controls)
    motion, motion_note = _motion_problems(request.get("motion"))
    # T07 passes only on evidence: a passed T07 test or a contrast pair that was
    # computed. Declared animations without a reduced-motion check are motion
    # problems and fail it. Controls alone, with every T07 test not run, are no
    # evidence, so the layer stays not_run.
    t07_passed = [t["name"] for t in tests if t["layer"] == "T07" and t["result"] == PASSED]
    contrast_checked = [c["id"] for c in controls
                        if c.get("foreground") and c.get("background")]
    if a11y or motion:
        layers["T07"] = FAILED
    elif layers["T07"] != FAILED:
        layers["T07"] = PASSED if t07_passed or contrast_checked else NOT_RUN
    a11y_note = ""
    if layers["T07"] == NOT_RUN:
        a11y_note = ("no T07 test passed and no control declared both foreground and "
                     "background, so contrast was not computed; T07 is not_run")
    device = device_report(request.get("device"))
    if layers["T08"] != FAILED:
        wanted = device["physicalDevice"] if request.get("requirePhysicalDevice") \
            else device["emulatorApi34"]
        layers["T08"] = PASSED if wanted == devicematrix.PASSED else \
            FAILED if wanted == devicematrix.FAILED else NOT_RUN
    if request.get("requirePhysicalDevice") and "T08" not in required:
        required.append("T08")
    if any(_is_interactive(c) for c in controls) and "T05" not in required:
        # A09: a screen with interactive controls always needs the UI interaction gate.
        required.append("T05")
    # A09: broken interactive controls fail the gate whatever requiredLayers lists.
    ok = all(layers[layer] == PASSED for layer in required) and layers["T05"] != FAILED
    migrate = bool(request.get("migrateToCompose"))
    return {
        "screen": request["screen"], "toolkit": toolkit, "ok": ok,
        "requiredLayers": required,
        "layers": {layer: {"name": LAYER_NAMES[layer], "verdict": layers[layer],
                           "tests": details[layer]} for layer in LAYERS},
        "composeMigration": ("requested explicitly" if migrate and toolkit == "xml"
                             else "not required" if toolkit == "xml" else "not applicable"),
        "testFramework": allowed[0],
        "interactionProblems": interaction,
        "staticRenderMatch": bool(static.get("match")),
        "staticRenderNote": ("a matching static render is not interaction evidence; the "
                             "interaction gate is judged on handlers, states and navigation"
                             if static.get("match") else ""),
        "accessibilityProblems": a11y, "motionProblems": motion, "motionNote": motion_note,
        "accessibilityEvidence": {"t07TestsPassed": t07_passed,
                                  "contrastChecked": contrast_checked},
        "accessibilityNote": a11y_note,
        "device": device,
    }


# Visual diff

TOLERANCE_PROFILES = {"strict": {"channelTolerance": 0, "maxRatio": 0.0},
                      "standard": {"channelTolerance": 2, "maxRatio": 0.001},
                      "relaxed": {"channelTolerance": 8, "maxRatio": 0.01}}
MIN_CALIBRATION_PAIRS = 2
MAX_CHANNEL_TOLERANCE = 24
MAX_RATIO = 0.05
VISUAL_KEYS = {"version", "pairs", "tolerance", "calibration", "masks", "baseline"}
VISUAL_PAIR_KEYS = {"id", "reference", "actual"}


def _one_line(text):
    """`text` with each control or line-breaking character escaped, so an
    untrusted key cannot split a one-line refusal."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
                   for c in str(text))


def check_visual(spec):
    """Shape problems of a visual diff spec."""
    if not isinstance(spec, dict) or spec.get("version") != VERSION:
        return ["version must be %d" % VERSION]
    found = ["unknown key %s" % _one_line(k) for k in sorted(set(spec) - VISUAL_KEYS)]
    pairs = spec.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        found.append("pairs must be a non empty list")
        pairs = []
    seen = set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, dict) or not _is_ident(pair.get("id")) or pair["id"] in seen:
            found.append("pair %d needs a unique identifier id" % index)
            continue
        seen.add(pair["id"])
        for key in sorted(set(pair) - VISUAL_PAIR_KEYS):
            if key == "masks":
                found.append("pair %s masks are not supported; put masks in the top-level "
                             "masks list" % pair["id"])
            else:
                found.append("pair %s unknown key %s" % (pair["id"], _one_line(key)))
        for key in ("reference", "actual"):
            if relative_path_problem(pair.get(key)):
                found.append("pair %s %s %s" % (pair["id"], key,
                                                relative_path_problem(pair.get(key))))
    tolerance = spec.get("tolerance", "standard")
    if tolerance is None:
        found.append("tolerance must be a profile name or an object")
    elif isinstance(tolerance, str):
        if tolerance not in TOLERANCE_PROFILES:
            found.append("tolerance profile must be one of %s" % ", ".join(TOLERANCE_PROFILES))
    elif not (isinstance(tolerance, dict) and _tolerance_ok(tolerance)):
        found.append("tolerance needs channelTolerance 0 to %d and maxRatio 0 to %s"
                     % (MAX_CHANNEL_TOLERANCE, MAX_RATIO))
    for index, mask in enumerate(_list_of(spec, "masks", found)):
        if not (isinstance(mask, list) and len(mask) == 4
                and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in mask)):
            found.append("mask %d must be [x, y, w, h] non-negative integers" % index)
    calibration = spec.get("calibration")
    if calibration is not None:
        approved = calibration.get("approvedPairs") if isinstance(calibration, dict) else None
        if not isinstance(approved, list) or any(
                not isinstance(p, dict) or relative_path_problem(p.get("reference"))
                or relative_path_problem(p.get("actual")) for p in approved):
            found.append("calibration approvedPairs must list reference and actual paths")
    baseline = spec.get("baseline")
    if baseline is not None:
        if not isinstance(baseline, dict):
            found.append("baseline must be an object")
        else:
            if baseline.get("author") is not None and not isinstance(baseline["author"], str):
                found.append("baseline author must be a string")
            for key in ("references",):
                if not all(isinstance(v, str) for v in _list_of(baseline, key, found,
                                                                "baseline " + key)):
                    found.append("baseline references must be paths")
            for index, update in enumerate(_list_of(baseline, "updates", found,
                                                    "baseline updates")):
                if not (isinstance(update, dict)
                        and not relative_path_problem(update.get("reference"))
                        and not relative_path_problem(update.get("candidate"))):
                    found.append("baseline update %d needs reference and candidate paths" % index)
            for index, approval in enumerate(_list_of(baseline, "approvals", found,
                                                      "baseline approvals")):
                if not isinstance(approval, dict):
                    found.append("baseline approval %d must be an object" % index)
    return found


def _tolerance_ok(tolerance):
    channel, ratio = tolerance.get("channelTolerance"), tolerance.get("maxRatio")
    return (isinstance(channel, int) and not isinstance(channel, bool)
            and 0 <= channel <= MAX_CHANNEL_TOLERANCE
            and isinstance(ratio, (int, float)) and not isinstance(ratio, bool)
            and 0 <= ratio <= MAX_RATIO)


def pixel_deltas(reference, actual):
    """Largest channel difference of each pixel of two PNG files, or None on a size mismatch."""
    wa, ha, ca, ra = designcheck.read_png(reference)
    wb, hb, cb, rb = designcheck.read_png(actual)
    if (wa, ha, ca) != (wb, hb, cb):
        return None
    deltas = []
    for y in range(ha):
        row_a, row_b = ra[y], rb[y]
        for x in range(wa):
            start = x * ca
            deltas.append(max(abs(row_a[start + i] - row_b[start + i]) for i in range(ca)))
    return deltas


def calibrate(approved):
    """Tolerances calibrated on approved pairs: `[(reference_bytes, actual_bytes)]`.

    The pairs are renders a reviewer accepted as equivalent (for example the
    same screen on two runners). The channel tolerance is the largest 99th
    percentile of the per-pixel channel difference among them; the ratio
    allows a quarter more than the largest share of pixels that still differ
    above that tolerance. Fewer than MIN_CALIBRATION_PAIRS pairs, a size
    mismatch, or a result above the caps is refused, so noisy renders cannot
    widen the tolerance silently.
    """
    if len(approved) < MIN_CALIBRATION_PAIRS:
        return None, "calibration needs at least %d approved pairs" % MIN_CALIBRATION_PAIRS
    all_deltas = []
    for reference, actual in approved:
        deltas = pixel_deltas(reference, actual)
        if deltas is None:
            return None, "an approved calibration pair differs in size or format"
        all_deltas.append(deltas)
    channel = 0
    for deltas in all_deltas:
        ordered = sorted(deltas)
        if ordered:
            channel = max(channel, ordered[int(0.99 * (len(ordered) - 1))])
    if channel > MAX_CHANNEL_TOLERANCE:
        return None, ("approved pairs differ by up to %d per channel, above the cap of %d; "
                      "the renders are not stable enough to calibrate" % (channel,
                                                                          MAX_CHANNEL_TOLERANCE))
    ratio = max(sum(1 for d in deltas if d > channel) / float(len(deltas) or 1)
                for deltas in all_deltas)
    allowed = round(ratio * 1.25, 6)
    if allowed > MAX_RATIO:
        return None, ("approved pairs differ on more than %s of their pixels; the renders are "
                      "not stable enough to calibrate" % MAX_RATIO)
    return {"channelTolerance": channel, "maxRatio": allowed}, ""


def visual_diff(spec, reader):
    """Compare each pair under calibrated tolerances and hold baseline updates.

    `reader` answers `read(relative_path) -> bytes` and `exists(relative_path)`
    inside the project. Nothing is written: an approved baseline update is
    reported for the reviewer to apply, never applied here.
    """
    problems = check_visual(spec)
    if problems:
        raise UiInputError("spec has %d problem(s): %s" % (len(problems), "; ".join(problems)))
    tolerance_spec = spec.get("tolerance", "standard")
    notes = []
    calibrated = False
    if spec.get("calibration") is not None:
        approved = [(reader.read(p["reference"]), reader.read(p["actual"]))
                    for p in spec["calibration"]["approvedPairs"]]
        try:
            tolerance, why = calibrate(approved)
        except ValueError:
            raise UiInputError("a calibration image is not a supported PNG") from None
        if tolerance is None:
            raise UiInputError(why)
        calibrated = True
        profile = "calibrated"
    elif isinstance(tolerance_spec, str):
        tolerance, profile = dict(TOLERANCE_PROFILES[tolerance_spec]), tolerance_spec
        notes.append("tolerance profile %s is not calibrated on approved renders of this "
                     "project" % profile)
    else:
        tolerance, profile = dict(tolerance_spec), "explicit"
        notes.append("explicit tolerance is not calibrated on approved renders of this project")
    masks = [tuple(m) for m in spec.get("masks", []) or []]
    baseline = _baseline_hold(spec.get("baseline") or {}, reader)
    approved_candidates = {u["reference"]: u["digest"] for u in baseline["updates"]
                           if u["state"] == "approved"}
    results = []
    for pair in spec["pairs"]:
        reference, actual = reader.read(pair["reference"]), reader.read(pair["actual"])
        try:
            diff = designcheck.image_diff(reference, actual, masks,
                                          tolerance["channelTolerance"], tolerance["maxRatio"])
        except ValueError:
            raise UiInputError("pair %s holds an unsupported PNG" % pair["id"]) from None
        verdict = PASSED if diff["same"] else FAILED
        why = diff["reason"] or ("" if diff["same"] else "%.4f%% of pixels changed"
                                 % (diff["ratio"] * 100))
        digest = hashlib.sha256(actual).hexdigest()
        if verdict == FAILED and approved_candidates.get(pair["reference"]) == digest:
            verdict, why = PASSED, "differs from the old reference; the new baseline was " \
                                   "approved by an independent reviewer"
        results.append({"id": pair["id"], "verdict": verdict, "ratio": round(diff["ratio"], 6),
                        "box": diff["box"], "reason": why, "actualDigest": digest})
    ok = all(r["verdict"] == PASSED for r in results) and not baseline["held"]
    return {"ok": ok, "tolerance": dict(tolerance, profile=profile, calibrated=calibrated),
            "masks": [list(m) for m in masks], "pairs": results, "baseline": baseline,
            "notes": notes + ["a visual match does not prove behavior; run the UI interaction "
                              "gate (aat ui-test) as well"]}


def _person(name):
    """A10: a name compared without case or whitespace differences."""
    return " ".join(name.split()).casefold()


def _baseline_hold(baseline, reader):
    """A10: reference images change only with an independent approval of the exact digest."""
    references = list(baseline.get("references") or [])
    author = baseline.get("author")
    approvals = [a for a in baseline.get("approvals", []) or [] if isinstance(a, dict)]
    updates, held = [], []
    for update in baseline.get("updates", []) or []:
        candidate = reader.read(update["candidate"])
        digest = hashlib.sha256(candidate).hexdigest()
        approvers = [_person(a.get("reviewer")) for a in approvals
                     if a.get("decision") == "approved" and a.get("digest") == digest
                     and isinstance(a.get("reviewer"), str) and a.get("reviewer").strip()]
        found = []
        if not isinstance(author, str) or not author.strip():
            found.append("the update names no author")
        else:
            found += designcheck.check_golden_change([update["reference"]],
                                                     [update["reference"]], _person(author),
                                                     approvers)
        stale = [a.get("reviewer") for a in approvals if a.get("decision") == "approved"
                 and a.get("digest") not in (None, digest)]
        if stale and found:
            found.append("an approval names another digest; the candidate changed after review")
        state = "approved" if not found else "held"
        entry = {"reference": update["reference"], "candidate": update["candidate"],
                 "digest": digest, "state": state, "problems": found,
                 "known": update["reference"] in references or not references}
        updates.append(entry)
        if state == "held":
            held.append(update["reference"])
    return {"references": references, "updates": updates, "held": held,
            "writes": 0,
            "policy": "reference images are immutable here; an update needs an approval from a "
                      "reviewer other than the author that names the candidate's SHA-256"}


# Text rendering

def render_contract(contract):
    lines = ["screen %s" % contract["screen"],
             "mode %s (%s)" % (contract["mode"], contract["modeId"]),
             "status %s" % contract["status"], "fidelity %s" % contract["fidelity"],
             "target %s" % contract["targetToolkit"],
             "compose migration %s" % contract["composeMigration"]]
    for source in contract["sources"]:
        lines.append("source %s %s %s%s" % (source["id"], source["kind"],
                                            "used" if source["used"] else "not used",
                                            " (fallback %s)" % source["fallback"]
                                            if source["fallback"] else ""))
    lines += ["disclaimer %s" % d for d in contract["disclaimers"]]
    for conflict in contract["conflicts"]:
        values = ", ".join("%s=%s (%s)" % (c["source"], c["value"], c["kind"])
                           for c in conflict["candidates"])
        lines.append("conflict %s.%s: %s; %s" % (
            conflict["element"], conflict["property"], values,
            "resolved by %s" % conflict["resolution"]["source"] if conflict["resolution"]
            else "unresolved"))
    for item in contract["inferred"]:
        lines.append("inferred %s.%s = %s from %s" % (item["element"], item["property"],
                                                      item["value"], item["source"]))
    for item in contract["untrustedText"]:
        if item["flags"]:
            lines.append("untrusted text %s flagged %s" % (item["key"], ", ".join(item["flags"])))
    for refused in contract["security"]["refused"]:
        lines.append("refused transfer %s to %s: %s" % (refused["source"], refused["endpoint"],
                                                         refused["reason"]))
    if contract["missingStates"]:
        lines.append("missing states %s" % " ".join(contract["missingStates"]))
    lines += ["problem %s" % p for p in contract["problems"]]
    lines += ["decision %s" % d for d in contract["decisions"]]
    return lines


def render_ui_test(result):
    lines = ["screen %s (%s)" % (result["screen"], result["toolkit"]),
             "gate %s" % ("passed" if result["ok"] else "failed"),
             "required %s" % " ".join(result["requiredLayers"]),
             "compose migration %s" % result["composeMigration"]]
    for layer, info in result["layers"].items():
        lines.append("%s %s %s" % (layer, info["name"], info["verdict"]))
    if result["staticRenderNote"]:
        lines.append("note %s" % result["staticRenderNote"])
    if result.get("accessibilityNote"):
        lines.append("note %s" % result["accessibilityNote"])
    for group in ("interactionProblems", "accessibilityProblems", "motionProblems"):
        lines += ["problem %s: %s" % (p["kind"], p["message"]) for p in result[group]]
    device = result["device"]
    lines.append("device level %s (emulator API 34 %s, physical device %s)" % (
        device["level"], device["emulatorApi34"], device["physicalDevice"]))
    if device["gap"]:
        lines.append("gap %s" % device["gap"])
    lines += ["note %s" % n for n in device["notes"]]
    return lines


def render_visual(result):
    tolerance = result["tolerance"]
    lines = ["visual diff %s" % ("passed" if result["ok"] else "failed"),
             "tolerance %s channel %d ratio %s" % (tolerance["profile"],
                                                   tolerance["channelTolerance"],
                                                   tolerance["maxRatio"])]
    for pair in result["pairs"]:
        lines.append("%s %s%s" % (pair["id"], pair["verdict"],
                                  (": " + pair["reason"]) if pair["reason"] else ""))
    for update in result["baseline"]["updates"]:
        lines.append("baseline %s %s%s" % (update["reference"], update["state"],
                                           (": " + "; ".join(update["problems"]))
                                           if update["problems"] else ""))
    lines += ["note %s" % n for n in result["notes"]]
    return lines
