"""Fast-path routing for small, well-scoped requests (DX-05).

evaluate() decides whether one request may skip planning and orchestration
and go straight to a single skill or specialist agent. The decision is
deterministic: the same request, limit and ranked candidates always give the
same result.

A request is eligible when every rule below holds:

    single scope     no escalation phrase matched (schema or migration,
                     multi-module or architecture, security-sensitive,
                     release or platform upgrade, greenfield or open-ended
                     brief, broad scope, several tasks in one request,
                     including two action clauses joined by "and", "&",
                     "plus" or a comma; an identifier, class name or file
                     name that is or contains a security word, such as
                     Session.kt, Otp, LoginViewModel or AuthRepository)
    bounded files    the files the request names or counts (digits or number
                     words such as "thirty five" or "one hundred") do not
                     exceed max_files; an open or unreadable count exceeds
                     it; and no named file is sensitive (the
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

# Verbs that start an action of their own. "and <verb>" after an earlier
# action verb joins a second task ("fix X and add Y"). Words that are as often
# nouns or part of one change ("test", "show", "use", "set") are left out.
ACTION_VERBS = ("add", "remove", "delete", "fix", "update", "improve", "create", "implement",
                "refactor", "rename", "rewrite", "write", "change", "move", "replace",
                "convert", "extract", "introduce", "increase", "decrease", "reduce", "enable",
                "disable", "migrate", "make", "build", "document", "optimize", "optimise",
                "clean up", "drop", "insert", "redesign", "upgrade", "bump", "translate",
                "localize", "localise", "support", "integrate", "wire up", "hook up",
                "redo", "restyle", "debug", "investigate", "speed up")
# Gerunds whose first word does not follow the plain "+ing" or "e" to "ing"
# rules of gerund().
DOUBLED_GERUNDS = {"debug": "debugging", "drop": "dropping"}


def gerund(verb):
    """The -ing form of an action verb: "add" "adding", "remove" "removing",
    "clean up" "cleaning up"."""
    first, _, rest = verb.partition(" ")
    if first in DOUBLED_GERUNDS:
        first = DOUBLED_GERUNDS[first]
    elif first.endswith("e") and not first.endswith("ee"):
        first = first[:-1] + "ing"
    else:
        first += "ing"
    return first + (" " + rest if rest else "")


_VERBS = "|".join(sorted(ACTION_VERBS, key=len, reverse=True))
_GERUNDS = "|".join(sorted((gerund(v) for v in ACTION_VERBS), key=len, reverse=True))
ACTION_VERB_RE = re.compile(r"(?<![a-z0-9])(?:%s|%s)(?![a-z0-9])" % (_VERBS, _GERUNDS))
# A joiner and the action verb or gerund after it: "and", "&", "plus", "+",
# "or", "then", ";", a "/" with spaces around it, a full stop that ends a
# sentence and a comma ("fix X and add Y", "fix X; then add Y", "fix X. Add
# Y", "fix X, adding Y"). A "/" inside a path or "and/or", a full stop inside
# a file name or number and a comma between file names do not count, because
# _joiner_text() keeps only the stand-alone forms and no verb follows them.
ACTION_JOIN_RE = re.compile(
    r"(?:(?<![a-z0-9])(?:and|plus|or|then)|&|\+|/|;|,|(?<!e g )(?<!i e )\.) "
    r"(?:(?:also|then|please|to) )?(?!making sure )(?:%s|%s)(?![a-z0-9])"
    % (_VERBS, _GERUNDS))
# Phrases that name one feature, although they read as a joiner and a verb:
# "drag and drop", "find and replace" and "search and replace", also with "&".
# Only these whole phrases are exempt; "search and add" still joins two tasks.
ONE_FEATURE_PHRASES = frozenset({"drag and drop", "drag & drop", "find and replace",
                                 "find & replace", "search and replace",
                                 "search & replace"})

# Security words that name a security boundary on their own. Each is matched
# as a whole identifier, class name or file name (Session, Pin.kt, Otp) and as
# a part of a camelCase, PascalCase or snake_case one (SessionManager,
# otp_input), singular or plural.
SECURITY_NAME_WORDS = frozenset({
    "session", "pin", "otp", "auth", "token", "key", "crypto", "keystore", "biometric",
    "password"})
# Security terms matched against the parts of an identifier or file name,
# singular or plural; "auth", "authent", "authori" and "crypt" also match as a
# prefix of a part.
IDENTIFIER_SECURITY_TERMS = SECURITY_NAME_WORDS | frozenset({
    "login", "logout", "signin", "passwd", "credential", "permission", "payment", "billing",
    "secret", "oauth", "passkey"})
# Security words that are ordinary English as a lowercase prose word ("pin the
# header", "the key point"). As one word they count only when capitalized,
# written as a file name or written as code in backticks (`pin`, `key`).
PROSE_SECURITY_WORDS = frozenset({"key", "keys", "pin", "pins"})
# Parts after "key" that make it keyboard input rather than a secret, as in
# KeyEvent or onKeyDown.
KEY_INPUT_PARTS = frozenset({"event", "events", "down", "up", "press", "pressed", "code",
                             "codes", "listener", "frame", "frames", "board", "pad", "line",
                             "lines", "word", "words", "stroke", "strokes", "s"})
IDENTIFIER_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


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
UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
         "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
         "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
         "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1000}
# Quantities with a fixed meaning that are not number words.
QUANTITIES = {"a": 1, "an": 1, "single": 1, "both": 2, "couple": 2, "pair": 2, "dozen": 12}
_NUMBER_WORD = "|".join(sorted(list(UNITS) + list(SCALES) + list(QUANTITIES),
                               key=len, reverse=True))
# One count: digits, or number words such as "thirty five", "twenty one" (after
# normalize, "twenty-one") or "one hundred and five", then up to two other
# words, then "file" or "files".
COUNT_RE = re.compile(r"(?<![a-z0-9])(\d+|(?:%s)(?: (?:and )?(?:%s))*)(?: [a-z]+){0,2} files?"
                      r"(?![a-z0-9])" % (_NUMBER_WORD, _NUMBER_WORD))
OPEN_COUNTS = ("several", "many", "multiple", "numerous", "dozens of", "lots of", "various",
               "few", "bunch of", "handful of", "hundreds of", "thousands of", "tons of",
               "loads of", "a lot of", "countless")
OPEN_COUNT_RE = re.compile(r"(?<![a-z0-9])(?:%s)(?: [a-z]+){0,2} files(?![a-z0-9])"
                           % "|".join(OPEN_COUNTS))
# A word just before "files" that looks like a quantity but is not one that
# number_value() reads, such as "50k", "fourty" or "zillion". It is taken as
# more files than the limit allows.
UNREADABLE_COUNT_RE = re.compile(
    r"(?<![a-z0-9])([a-z]*\d[a-z0-9]*|[a-z]+(?:teen|ty|ties|illions?|hundreds|thousands))"
    r"(?: [a-z]+){0,2} files(?![a-z0-9])")
PLURAL_FILES_RE = re.compile(r"(?<![a-z0-9])files(?![a-z0-9])")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S", re.MULTILINE)


class FastPathError(ValueError):
    """A request or limit that cannot be evaluated. The message names no path."""


def normalize(text):
    """Lowercased words separated by single spaces."""
    return " ".join(re.findall(r"[a-z0-9]+", str(text).casefold()))


def _matches(pattern, text):
    return [m.group(0) for m in re.finditer(_WORD % pattern, text)]


def _joiner_text(text):
    """Like normalize(), but "&", ",", ";", a "/" or "+" with white space on both
    sides and a full stop before white space are kept as words of their own.
    "app/src/main/Foo.kt", "and/or", "c++", "1.5" and "v2.0.1" keep none."""
    tokens = re.findall(r"[a-z0-9]+|[&,;]|(?<!\S)[/+](?!\S)|\.(?=\s)", str(text).casefold())
    return re.sub(r" ([,;])", r"\1", " ".join(tokens))


def action_conjunctions(text):
    """Sorted joiner phrases that start a second, independent action.

    "fix the crash and add a unit test", "fix crash in cart & add a unit
    test", "fix the crash plus add a unit test", "fix the crash, add a unit
    test", "fix the crash and adding tests", "fix the crash; then add a unit
    test", "fix the crash or add a unit test", "fix the crash / add a unit
    test", "fix the crash. Add a unit test" and "fix the crash, adding a unit
    test" join two actions. "fix the crash in HomeScreen.kt and
    HomeViewModel.kt", "fix A.kt, B.kt", "add a header and a footer" or "add
    drag and drop" joins two objects of one action, or names one feature, and
    is not reported.
    A phrase counts only when an action verb or its gerund also comes before
    it.
    """
    joined = _joiner_text(text)
    found = set()
    for match in ACTION_JOIN_RE.finditer(joined):
        before = joined[:match.start()]
        previous = re.findall(r"[a-z0-9]+", before)[-1:]
        if " ".join(previous + [match.group(0)]) in ONE_FEATURE_PHRASES:
            continue
        if ACTION_VERB_RE.search(before):
            found.add(match.group(0))
    return sorted(found)


def identifier_parts(identifier):
    """Lowercased camelCase, PascalCase and snake_case parts of one identifier."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", identifier)
    return [p.casefold() for p in re.split(r"[\s_\-]+|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])",
                                           spaced) if p]


def _security_part(parts, index):
    part = parts[index]
    previous = parts[index - 1] if index else ""
    following = parts[index + 1] if index + 1 < len(parts) else ""
    if part in ("token", "tokens") and previous == "design":
        return False
    if part in ("key", "keys") and following in KEY_INPUT_PARTS:
        return False
    if (part, following) in (("sign", "in"), ("sign", "up"), ("sign", "out"), ("log", "in"),
                             ("log", "out")):
        return True
    if part.startswith(("authent", "authori", "crypt")):
        return True
    return part in IDENTIFIER_SECURITY_TERMS or (part.endswith("s")
                                                 and part[:-1] in IDENTIFIER_SECURITY_TERMS)


FILE_SUFFIX_RE = re.compile(r"\.(?:%s)(?![\w-])" % "|".join(FILE_EXTENSIONS), re.IGNORECASE)


# A Markdown code span such as `pin` or `key`, which marks code, not prose.
CODE_SPAN_RE = re.compile(r"`[^`\n]+`")


def _single_security_word(text, match):
    """Whether a one-part identifier is a security name word on its own:
    Session, Otp, Pin.kt, `pin` or auth. A lowercase "key" or "pin" counts
    only as a file name or inside backticks; "Key" before a key input word
    (Key events) and "Tokens" after "design" do not count."""
    word = match.group(0).casefold()
    base = word[:-1] if word.endswith("s") and word[:-1] in SECURITY_NAME_WORDS else word
    if base not in SECURITY_NAME_WORDS:
        return False
    as_file = bool(FILE_SUFFIX_RE.match(text, match.end()))
    as_code = any(span.start() < match.start() and match.end() < span.end()
                  for span in CODE_SPAN_RE.finditer(text))
    if (word in PROSE_SECURITY_WORDS and not as_file and not as_code
            and not match.group(0)[0].isupper()):
        return False
    before = re.findall(r"[a-z0-9]+", text[:match.start()].casefold())[-1:]
    after = re.findall(r"[a-z0-9]+", text[match.end():].casefold())[:1]
    if as_file:
        after = []
    return _security_part(before + [word] + after, len(before))


def security_identifiers(text):
    """Sorted identifiers, class names and file names that are or contain a
    security word, such as Session.kt, Otp, LoginViewModel.kt, AuthRepository
    or session_store."""
    text = str(text)
    found = set()
    for match in IDENTIFIER_RE.finditer(text):
        token = match.group(0)
        parts = identifier_parts(token)
        if len(parts) > 1:
            if any(_security_part(parts, i) for i in range(len(parts))):
                found.add(token)
        elif _single_security_word(text, match):
            found.add(token)
    return sorted(found)


def escalation_hits(text):
    """{code: sorted matched phrases} of the escalation triggers in text."""
    normalized = normalize(text)
    hits = {}
    for code, _, _, _, patterns in TRIGGERS:
        found = {m for p in patterns for m in _matches(p, normalized)}
        if code == "security_sensitive":
            found.update(security_identifiers(text))
        elif code == "multiple_tasks":
            found.update(action_conjunctions(text))
        if found:
            hits[code] = sorted(found)
    return hits


def file_references(text):
    """Sorted unique file names or paths the request names."""
    return sorted({m.group(1).strip("./") or m.group(1) for m in FILE_RE.finditer(str(text))})


def number_value(phrase):
    """The whole number a count phrase states: digits, number words or a quantity.

    "thirty five" is 35, "twenty one" 21, "one hundred and five" 105 and
    "a dozen" 12. None when the phrase is not a number.
    """
    words = phrase.split()
    if len(words) == 1 and words[0].isdigit():
        return int(words[0])
    total = current = 0
    seen = False
    for index, word in enumerate(words):
        if word == "and":
            continue
        if word in UNITS:
            current += UNITS[word]
        elif word in SCALES:
            current = (current or 1) * SCALES[word]
            if SCALES[word] >= 1000:
                total, current = total + current, 0
        elif word in QUANTITIES:
            value = QUANTITIES[word]
            if value == 1 and index + 1 < len(words):
                continue  # "a hundred", "a dozen": the article multiplies by one
            current = current * value if current and value > 1 else current + value
        else:
            return None
        seen = True
    return total + current if seen else None


def file_estimate(text, max_files):
    """(estimated file count, list of reasons, open-ended flag)."""
    names = file_references(text)
    normalized = normalize(re.sub(r"(?<=\d)[,_](?=\d{3}(?!\d))", "", str(text)))
    open_spans = [m.span() for m in OPEN_COUNT_RE.finditer(normalized)]
    counts = []
    for match in COUNT_RE.finditer(normalized):
        value = number_value(match.group(1))
        overlaps = any(start < match.end() and match.start() < end for start, end in open_spans)
        if value is not None and not overlaps:
            counts.append(value)
    reasons = []
    open_ended = bool(open_spans)
    unreadable = [m.group(1) for m in UNREADABLE_COUNT_RE.finditer(normalized)
                  if number_value(m.group(1)) is None]
    estimate = max([len(names)] + counts)
    if names:
        reasons.append("names %d file(s): %s" % (len(names), ", ".join(names)))
    if counts:
        reasons.append("states a count of %d file(s)" % max(counts))
    if open_ended:
        estimate = max(estimate, max_files + 1)
        reasons.append("states an open number of files")
    if unreadable:
        estimate = max(estimate, max_files + 1)
        open_ended = True
        reasons.append("states a count that is not understood (%s); assumed above the limit"
                       % ", ".join(sorted(set(unreadable))))
    if estimate < 2 and not counts and PLURAL_FILES_RE.search(normalized):
        estimate = 2
        reasons.append("mentions files without a count; assumed to touch at least two")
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
