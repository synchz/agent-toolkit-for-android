"""Fast-path routing for small, well-scoped requests (DX-05).

evaluate() decides whether one request may skip planning and orchestration
and go straight to a single skill or specialist agent. The decision is
deterministic: the same request, limit and ranked candidates always give the
same result.

A request is eligible when every rule below holds:

    single scope     no escalation phrase matched (schema or migration,
                     multi-module or architecture, security-sensitive,
                     release or platform upgrade, greenfield or open-ended
                     brief, broad scope, several tasks in one request)
    bounded files    the files the request names or counts do not exceed
                     max_files, and no named file is sensitive (the
                     manifest, settings.gradle, a version catalog, a Room
                     schema directory, a keystore)
    short            at most MAX_WORDS words
    one clear match  the top installed skill or agent scores at least
                     MIN_SCORE and is not itself a multi-step capability
                     such as orchestrate or feature-planner

An eligible request is routed to that capability with its invocation and the
reasons it ranked first. An ineligible request returns eligible=false, every
escalation reason, and a recommendation: Vibe Mode for a greenfield,
open-ended or unmatched brief, otherwise planning plus `aat orchestrate`.

The candidates are the ranked routing summaries of the capability registry
(registry.Registry.search); the command line passes them in. This is a
workflow module: standard library and workflow modules only, no file or
network access.
"""

from __future__ import annotations

import re

import orchestration_patterns

SCHEMA_VERSION = 1
DEFAULT_MAX_FILES = 3
MAX_FILES_LIMIT = 50
MAX_REQUEST_CHARS = 4000
MAX_WORDS = 60
MIN_SCORE = 3.0
ROUTED_KINDS = ("skill", "agent")
PLUGIN = "agent-toolkit-for-android"

FAST_PATH = "fast-path"
ORCHESTRATE = "orchestrate"
VIBE = "vibe"

# Capabilities whose own purpose is to plan, split or stage several steps. A
# request whose best match is one of them is not a single-step change.
MULTI_STEP = frozenset({
    "orchestrate", "planning-and-task-breakdown", "feature-planner", "feature-vertical-slice",
    "android-select-architecture", "modularization", "deprecation-and-migration",
    "room-migration-planner", "android-architect", "shipping-and-launch"})

_WORD = r"(?<![a-z0-9])(?:%s)(?![a-z0-9])"

# (code, recommendation, specialist to involve or None, message, patterns).
# Patterns match the request lowercased with every run of other characters
# turned into one space, so "multi-module" reads "multi module".
TRIGGERS = (
    ("schema_migration", ORCHESTRATE, "room-migration-planner",
     "changes a database schema or migrates data; plan the migration and its tests",
     (r"migrat\w*", r"schemas?", r"auto ?migrations?", r"export ?schema",
      r"(?:database|db|room) (?:version|entity|entities|table|tables|column|columns)",
      r"(?:alter|drop|rename) (?:the )?tables?",
      r"add(?:ing)? (?:a |an )?(?:new )?columns?")),
    ("multi_module", ORCHESTRATE, "android-architect",
     "spans several modules or changes the architecture",
     (r"multi ?modules?", r"modulari[sz]\w*", r"architecture\w*", r"re ?architect\w*",
      r"restructur\w*", r"module boundar\w*", r"dependency graph",
      r"(?:across|between) (?:all |the |several |multiple |many )?(?:gradle )?modules",
      r"(?:every|all|several|multiple|many) (?:the )?(?:gradle )?modules",
      r"(?:new|another|extra) (?:gradle |feature |core )?modules?",
      r"(?:split|extract)\w* (?:\w+ ){0,3}(?:into|to) (?:\w+ ){0,2}modules?",
      r"convention plugins?", r"settings gradle")),
    ("security_sensitive", ORCHESTRATE, "android-security-reviewer",
     "touches authentication, credentials, permissions or another security boundary",
     (r"secur\w*", r"auth", r"oauth\w*", r"authenticat\w*", r"authori[sz]\w*",
      r"logins?", r"logouts?", r"log (?:in|out) (?:screen|flow|page|form|button)s?",
      r"sign ?(?:in|up|out)", r"passwords?", r"passkeys?", r"credentials?",
      r"(?<!design )tokens?", r"encrypt\w*", r"decrypt\w*", r"keystores?", r"certificates?",
      r"pinning", r"permissions?", r"secrets?", r"api ?keys?", r"biometric\w*",
      r"payments?", r"billing", r"signing", r"pii", r"exported", r"cleartext",
      r"network security", r"webviews?")),
    ("release_or_upgrade", ORCHESTRATE, "android-release-engineer",
     "prepares a release or upgrades the platform or build toolchain",
     (r"release (?:candidate|notes|signing|track)s?",
      r"(?:cut|prepare|ship)\w* (?:a |the )?release",
      r"publish\w*",
      r"play (?:store|console)", r"staged rollouts?",
      r"(?:upgrad|bump|updat)\w* (?:the )?(?:agp|gradle|kotlin|android gradle plugin|"
      r"compose bom|target ?sdk|compile ?sdk|min ?sdk)",
      r"target ?sdk", r"compile ?sdk", r"min ?sdk", r"version catalog")),
    ("greenfield_brief", VIBE, None,
     "describes a new app or product rather than one change; clarify it first",
     (r"(?:build|create|make|start|develop|design|write)\w* (?:me )?(?:a|an) "
      r"(?:new |whole |full |complete |simple |basic |small )*(?:android )?(?:apps?|applications?)",
      r"(?:build|create|develop)\w* (?:my|our) (?:new |first )?(?:android )?"
      r"(?:apps?|applications?)",
      r"from scratch", r"greenfield", r"mvp", r"app idea", r"product (?:brief|idea|spec)",
      r"an app (?:that|which|for|like|to)", r"new (?:android )?(?:app|application|project)")),
    ("broad_scope", ORCHESTRATE, None,
     "reaches across the whole app rather than one bounded place",
     (r"entire", r"whole (?:app|project|codebase|code base)",
      r"(?:all|every) (?:the )?(?:screens?|features?|files?|classes|viewmodels?)",
      r"everywhere", r"throughout", r"across the (?:app|codebase|code base|project)",
      r"end to end", r"codebase wide", r"app wide")),
    ("multiple_tasks", ORCHESTRATE, None,
     "asks for several tasks at once; split it into one task each",
     (r"and then", r"and also", r"as well as", r"after that", r"followed by",
      r"then also")),
)

# A named file whose change reaches beyond one place, whatever the request says.
SENSITIVE_FILES = (
    ("androidmanifest.xml", "security_sensitive"),
    ("network_security_config", "security_sensitive"),
    ("keystore", "security_sensitive"),
    (".jks", "security_sensitive"),
    ("settings.gradle", "multi_module"),
    ("libs.versions.toml", "release_or_upgrade"),
    ("/schemas/", "schema_migration"),
    ("/migrations/", "schema_migration"),
)

FILE_EXTENSIONS = ("kt", "kts", "java", "xml", "gradle", "toml", "json", "pro", "properties",
                   "png", "webp", "svg", "md", "txt", "yaml", "yml", "sq", "aidl", "cpp",
                   "c", "h")
FILE_RE = re.compile(r"(?<![\w./-])([\w./-]*\w\.(?:%s))(?![\w-])" % "|".join(FILE_EXTENSIONS),
                     re.IGNORECASE)
NUMBERS = {"a": 1, "an": 1, "one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5,
           "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
           "twelve": 12, "fifteen": 15, "twenty": 20}
OPEN_COUNTS = ("several", "many", "multiple", "numerous", "dozens of", "lots of", "various")
COUNT_RE = re.compile(r"(?<![a-z0-9])(\d+|%s)(?: [a-z]+){0,2} files?(?![a-z0-9])"
                      % "|".join(sorted(NUMBERS, key=len, reverse=True)))
OPEN_COUNT_RE = re.compile(r"(?<![a-z0-9])(?:%s)(?: [a-z]+){0,2} files(?![a-z0-9])"
                           % "|".join(OPEN_COUNTS))
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S", re.MULTILINE)


class FastPathError(ValueError):
    """A request or limit that cannot be evaluated. The message names no path."""


def normalize(text):
    """Lowercased words separated by single spaces."""
    return " ".join(re.findall(r"[a-z0-9]+", str(text).casefold()))


def _matches(pattern, text):
    return [m.group(0) for m in re.finditer(_WORD % pattern, text)]


def escalation_hits(text):
    """{code: sorted matched phrases} of the escalation triggers in text."""
    normalized = normalize(text)
    hits = {}
    for code, _, _, _, patterns in TRIGGERS:
        found = sorted({m for p in patterns for m in _matches(p, normalized)})
        if found:
            hits[code] = found
    return hits


def file_references(text):
    """Sorted unique file names or paths the request names."""
    return sorted({m.group(1).strip("./") or m.group(1) for m in FILE_RE.finditer(str(text))})


def file_estimate(text, max_files):
    """(estimated file count, list of reasons, open-ended flag)."""
    names = file_references(text)
    normalized = normalize(text)
    counts = []
    for match in COUNT_RE.finditer(normalized):
        word = match.group(1)
        counts.append(int(word) if word.isdigit() else NUMBERS[word])
    reasons = []
    open_ended = bool(OPEN_COUNT_RE.search(normalized))
    estimate = max([len(names)] + counts)
    if names:
        reasons.append("names %d file(s): %s" % (len(names), ", ".join(names)))
    if counts:
        reasons.append("states a count of %d file(s)" % max(counts))
    if open_ended:
        estimate = max(estimate, max_files + 1)
        reasons.append("states an open number of files")
    if estimate == 0:
        estimate = 1
        reasons.append("names no file; assumed to touch one")
    return estimate, reasons, open_ended


def _trigger(code):
    for item in TRIGGERS:
        if item[0] == code:
            return item
    raise KeyError(code)


def _check_limit(max_files):
    if isinstance(max_files, bool) or not isinstance(max_files, int):
        raise FastPathError("--max-files must be a whole number")
    if not 1 <= max_files <= MAX_FILES_LIMIT:
        raise FastPathError("--max-files must be between 1 and %d" % MAX_FILES_LIMIT)


def check_request(request):
    """The request stripped, or FastPathError."""
    if not isinstance(request, str):
        raise FastPathError("--request must be text")
    text = request.strip()
    if not text:
        raise FastPathError("--request is empty")
    if len(text) > MAX_REQUEST_CHARS:
        raise FastPathError("--request is longer than %d characters" % MAX_REQUEST_CHARS)
    if not normalize(text):
        raise FastPathError("--request has no words")
    return text


def _routable(candidates):
    """Installed skill and agent rows, in the given rank order."""
    return [c for c in candidates
            if isinstance(c, dict) and c.get("installed") and c.get("kind") in ROUTED_KINDS
            and isinstance(c.get("canonical_name"), str)]


def _route_row(row):
    return {"id": row.get("id"), "canonical_name": row["canonical_name"], "kind": row["kind"],
            "pack": row.get("pack"), "score": row.get("score"),
            "invocation": row.get("invocation"), "summary": row.get("summary", ""),
            "reasons": list(row.get("reasons") or [])}


def _recommendation(mode, plugin, specialists):
    if mode == FAST_PATH:
        return None
    if mode == VIBE:
        return {"mode": VIBE,
                "command": 'aat vibe preview --prompt "<request>" --project-root <project>',
                "next": 'aat vibe start --prompt "<request>" --project-root <project>',
                "why": "Vibe Mode clarifies the requirements and plans every epic before "
                       "any change",
                "specialists": specialists}
    return {"mode": ORCHESTRATE,
            "command": "aat orchestrate --root <project> --plan <plan.json>",
            "next": "plan the tasks first with /%s:planning-and-task-breakdown" % plugin,
            "why": "full orchestration splits the work into bounded, verified tasks",
            "specialists": specialists}


def evaluate(request, candidates, max_files=DEFAULT_MAX_FILES, plugin=PLUGIN):
    """The fast-path decision for one request.

    request: the user's request text.
    candidates: ranked registry summaries (id, canonical_name, kind, pack,
    installed, score, reasons, invocation, summary), best first.
    max_files: the largest number of files a fast-path change may touch.
    """
    text = check_request(request)
    _check_limit(max_files)
    if not isinstance(candidates, list):
        raise FastPathError("candidates must be a list")
    escalations = []

    def escalate(code, message, matched=()):
        trigger = next((t for t in TRIGGERS if t[0] == code), None)
        escalations.append({
            "code": code, "message": message, "matched": sorted(set(matched)),
            "recommendation": trigger[1] if trigger else ORCHESTRATE,
            "specialist": trigger[2] if trigger else None})

    for code, found in escalation_hits(text).items():
        escalate(code, "the request " + _trigger(code)[3], found)
    items = LIST_ITEM_RE.findall(text)
    if len(items) > 1 and "multiple_tasks" not in {e["code"] for e in escalations}:
        escalate("multiple_tasks", "the request lists %d items; give one task at a time"
                 % len(items), ["%d list items" % len(items)])
    words = len(normalize(text).split())
    if words > MAX_WORDS:
        escalations.append({
            "code": "open_ended", "matched": ["%d words" % words],
            "message": "the request has %d words, more than %d; a long brief usually holds "
                       "several scopes" % (words, MAX_WORDS),
            "recommendation": VIBE, "specialist": None})

    estimate, file_reasons, _ = file_estimate(text, max_files)
    names = file_references(text)
    for name in names:
        folded = "/" + name.casefold()
        for marker, code in SENSITIVE_FILES:
            if marker in folded:
                escalate(code, "the request names %s; a change there %s"
                         % (name, _trigger(code)[3]), [name])
                break
    if estimate > max_files:
        escalations.append({
            "code": "too_many_files", "matched": ["%d files" % estimate],
            "message": "the request touches about %d file(s), more than the limit of %d"
                       % (estimate, max_files),
            "recommendation": ORCHESTRATE, "specialist": None})

    routable = _routable(candidates)
    top = routable[0] if routable else None
    score = top.get("score") if top else None
    if top is None or not isinstance(score, (int, float)) or score < MIN_SCORE:
        escalations.append({
            "code": "no_clear_match", "matched": [],
            "message": "no single installed skill or agent matches clearly (best score %s, "
                       "needed %.1f)" % ("none" if score is None else "%.2f" % score,
                                         MIN_SCORE),
            "recommendation": VIBE, "specialist": None})
    elif top["canonical_name"] in MULTI_STEP:
        escalations.append({
            "code": "multi_step_capability", "matched": [top["canonical_name"]],
            "message": "the best match %s is a multi-step capability, not a single change"
                       % top["canonical_name"],
            "recommendation": ORCHESTRATE, "specialist": top["canonical_name"]})

    escalations.sort(key=lambda e: (e["code"], e["message"]))
    eligible = not escalations
    if eligible:
        mode = FAST_PATH
    elif any(e["recommendation"] == VIBE for e in escalations):
        mode = VIBE
    else:
        mode = ORCHESTRATE
    specialists = sorted({e["specialist"] for e in escalations if e["specialist"]})

    route = _route_row(top) if eligible else None
    rationale = []
    if eligible:
        rationale.append("single scope: no schema, migration, multi-module, security, "
                         "release, greenfield, broad-scope or multi-task phrase matched")
        rationale.append("about %d file(s), within the limit of %d" % (estimate, max_files))
        rationale.append("best match %s %s (score %.2f, at least %.1f needed)"
                         % (top["kind"], top["canonical_name"], score, MIN_SCORE))
        rationale += ["ranked on %s" % r for r in route["reasons"][:3]]
        if len(routable) > 1:
            runner = routable[1]
            rationale.append("next best %s %s (score %s)"
                             % (runner["kind"], runner["canonical_name"],
                                runner.get("score")))
    alternatives = [_route_row(r) for r in routable[1:3]] if eligible else []
    tier = orchestration_patterns.route_model({"files": estimate, "goal": text})
    return {
        "schemaVersion": SCHEMA_VERSION,
        "request": text,
        "eligible": eligible,
        "mode": mode,
        "maxFiles": max_files,
        "estimatedFiles": estimate,
        "files": names,
        "fileReasons": file_reasons,
        "words": words,
        "route": route,
        "alternatives": alternatives,
        "rationale": rationale,
        "escalations": escalations,
        "recommendation": _recommendation(mode, plugin, specialists),
        "modelRoute": {"tier": tier["tier"], "model": tier["model"],
                       "rationale": tier["rationale"]},
    }


def render(result):
    """Text lines of a decision."""
    lines = ["fast-path %s" % ("eligible" if result["eligible"] else "not eligible"),
             "files about %d of at most %d" % (result["estimatedFiles"], result["maxFiles"])]
    lines += ["file %s" % r for r in result["fileReasons"]]
    route = result["route"]
    if route is not None:
        lines.append("route %s %s (%s, score %.2f)" % (route["kind"], route["canonical_name"],
                                                       route["id"], route["score"]))
        lines.append("invoke %s" % (route["invocation"] or route["canonical_name"]))
        lines += ["why %s" % r for r in result["rationale"]]
    for item in result["escalations"]:
        lines.append("escalate %s: %s" % (item["code"], item["message"]))
    recommendation = result["recommendation"]
    if recommendation is not None:
        lines.append("recommend %s: %s" % (recommendation["mode"], recommendation["command"]))
        lines.append("then %s" % recommendation["next"])
        if recommendation["specialists"]:
            lines.append("involve %s" % ", ".join(recommendation["specialists"]))
    tier = result["modelRoute"]
    lines.append("tier %s (%s)" % (tier["tier"] or "refused", tier["model"] or "none"))
    lines.append("nothing was changed and no build was run")
    return lines
