#!/usr/bin/env python3
"""Vibe Mode: one product prompt or brief in, a traced and orchestrated app run out.

A Vibe Mode run is a parent run over the orchestrator. It takes a product
prompt, a Markdown brief or a JSON brief and carries it through:

1. Intake (VM-01). `new` starts a greenfield scope profile; `existing` reads
   the project with `inspect_project` (static, no Gradle) and combines that
   profile with the enhancement scope. A brief may hold one story, a flat
   list of requirements or several epics with dependencies.
2. Normalization (VM-02). Requirements get stable ids (`REQ-001`, ...),
   acceptance criteria, an MVP boundary (in scope or out of scope) and the
   requirement revision and digest of the clarification ledger. An amended
   brief keeps the id of every requirement whose text did not change.
3. Clarification (VM-05, VM-06). `clarification.open_ledger` asks the
   business questions the scope leaves open. While a blocking one is open
   the run waits durably in `waiting_for_input`: nothing is planned or
   started and nothing is answered by the toolkit. Answers come from the
   owner or a delegated architect named at start, in their true role; an
   identity that names the toolkit, a worker or another automated actor is
   refused. An amendment moves the requirement revision on, invalidates the
   current plan and moves the run to `replan_required`.
4. Planning (VM-03, VM-07). The in-scope requirements are grouped into
   epics (those the brief names, then themed epics for the rest), ordered
   as a dependency graph (a cycle is refused), split into stories and tasks,
   and each task is given verification checks and the skills and agents
   `registry` ranks first for it. `requirements-traceability.json` links
   every requirement to its epics, stories, tasks and checks;
   `traceability_problems` reports orphan tasks and uncovered requirements,
   and a plan with problems is never executed.
5. Execution. The plan becomes one orchestrator plan whose task dependencies
   carry the epic order, and `orchestrator.Orchestrator` runs it in the
   preset mode (quick, standard, thorough or enterprise) with every one of
   its gates: isolated worktrees, allowed paths, independent verification,
   zero-test rejection, review and approval. The business scope, with the
   recorded answers as decisions, is handed to the orchestrated run, so its
   packets and evidence are bound to the same requirements.
6. Recording and export. Every run is recorded with `recorder` from intake
   on: questions, answers and refusals, requirement changes, plans and their
   invalidation, orchestration progress and exports. `export` writes the
   public-safe bundle of `exporter` to a local directory.

Everything a run keeps lives in its run directory, which must lie outside the
project: `vibe-run.json` (the sealed state), `requirements.json`,
`vibe-plan.json`, `requirements-traceability.json`, `recording/` and, once
executed, the orchestrator store `orchestrator/`. Superseded plans are moved
to `stale/`. Nothing is uploaded and nothing outside the run directory is
written, except what the orchestrator writes in its own store.

This module is wiring: it is imported by `aat.py` and by its tests.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import checkpoint  # noqa: E402
import clarification  # noqa: E402
import contracts  # noqa: E402
import exporter  # noqa: E402
import inspect_project  # noqa: E402
import orchestrator  # noqa: E402
import recorder  # noqa: E402
import registry  # noqa: E402
import runtime  # noqa: E402

SCHEMA_VERSION = 1
PROJECT_MODES = contracts.VIBE_PROJECT_MODES
NEW, EXISTING = PROJECT_MODES
PRESETS = contracts.VIBE_PRESETS
# Run states.
WAITING_FOR_INPUT = "waiting_for_input"
PLANNED = "planned"
RUNNING = "running"
REPLAN_REQUIRED = "replan_required"
COMPLETED = "completed"
FAILED = "failed"
STATES = (WAITING_FOR_INPUT, PLANNED, RUNNING, REPLAN_REQUIRED, COMPLETED, FAILED)

STATE_FILE = "vibe-run.json"
REQUIREMENTS_FILE = "requirements.json"
PLAN_FILE = "vibe-plan.json"
TRACE_FILE = "requirements-traceability.json"
ORCHESTRATOR_DIR = "orchestrator"
STALE_DIR = "stale"
RUN_ID = re.compile(r"^VIBE-[0-9a-f]{12}$")
PREVIEW_RUN_ID = "VIBE-preview"
DEFAULT_OWNER = "owner:product-owner"
DEFAULT_MODULE = {"path": ":app", "directory": "app"}
CHECK_SUFFIX = "testDebugUnitTest"
MAX_BRIEF_BYTES = 512 * 1024
MAX_REQUIREMENTS = 200
MAX_TEXT = 2000
ACTOR = "vibe:main"
CLARIFICATION_ACTOR = "vibe:clarification"
TOOLKIT_ROOT = SCRIPTS.parent
FOUNDATION_CRITERION = "The project builds and its unit tests run."
BRIEF_KEYS = {"title", "summary", "prompt", "requirements", "epics", "out_of_scope",
              "acceptance_criteria", "decisions", "required_reviews"}
EPIC_KEYS = {"id", "title", "depends_on", "requirement_ids", "requirements", "stories",
             "allowed_paths"}
STORY_KEYS = {"id", "title", "text", "acceptance_criteria", "requirement_ids"}
REQUIREMENT_KEYS = {"id", "text", "acceptance_criteria", "mvp", "required_reviews"}
REQ_ID = re.compile(r"^REQ-(\d{3,})$")
# Themed epics for requirements a brief does not place in an epic. A
# verification requirement (VERIFICATION) goes to `verification`; otherwise
# the first theme whose pattern matches wins and `core` takes the rest.
# `after` names the themes an epic depends on when they are present. When the
# core requirements name two or more different screens, each named screen is
# its own core epic (see `_feature`).
THEMES = (
    ("accounts", "Accounts and access",
     r"\b(?:accounts?|sign(?:s|ed)?[- ]?(?:in|up|out)|log(?:s|ged)?[- ]?(?:in|out)|logins?|"
     r"passwords?|passkeys?|user profiles?|roles?|admins?|team members?)\b",
     ("foundation",), "sign in authentication credential manager"),
    ("payments", "Payments and subscriptions",
     r"\b(?:purchas\w*|subscri\w*|billing|payments?|checkout|refunds?|premium)\b",
     ("foundation", "accounts"), "billing purchases security"),
    ("notifications", "Notifications and background work",
     r"\b(?:remind\w*|notif\w*|alarms?|push messages?|background|schedul\w*|periodic\w*)\b",
     ("foundation", "core"), "background work notifications workmanager"),
    ("data", "Data, storage and sync",
     r"\b(?:offline|sync\w*|cach\w*|database|backups?|export\w*|import\w*|cloud|"
     r"stor(?:e|ed|es|age) (?:locally|on (?:the )?device)|room[- ](?:backed|database|entit\w*)|"
     r"shared (?:[\w-]+ )?state|persist\w*|repositor(?:y|ies))\b",
     ("foundation",), "room offline sync storage repository"),
    ("settings", "Settings and preferences",
     r"\b(?:settings?|preferences?|dark mode|themes?|app language)\b",
     ("foundation",), "datastore preferences settings"),
    ("core", "Core features", None, ("foundation", "accounts", "data"), "feature"),
    ("navigation", "Navigation between screens",
     r"\b(?:(?:bottom|top|tab|side) (?:navigation|nav|bar)|navigation (?:bar|rail|drawer|graph)|"
     r"nav (?:bar|graph)|tab bar|(?:primary|top[- ]level|navigation) destinations?)\b",
     ("foundation", "core", "data"), "navigation compose routes back stack"),
    ("verification", "Verification and tests", None,
     ("foundation", "accounts", "payments", "notifications", "data", "settings", "core",
      "navigation"), "testing unit tests compose ui tests verification"),
)
# Matching order of the themes: verification first, core last.
THEME_MATCH = ("verification", "accounts", "payments", "notifications", "navigation", "data",
               "settings", "core")
# A requirement about checking the work, not a product feature: it starts
# with "verify" or "verification" and names what the work is checked by or
# for (automated tests, lint, the build, behavior, regressions, new or
# changed screens), asks to add, write or run tests, or starts with a kind of
# automated test. "Verify the PIN", "Verify email addresses with a test
# email", "Verify new users ... before their first build of a garden", "Add
# a test purchase flow" or "Add test and debug menus" are product features
# and are not verification.
VERIFICATION = re.compile(
    r"^\s*verif(?:y|ies|ication)\b(?=.*\b(?:"
    r"(?:unit|ui|instrumented|integration|screenshot|automated|compose|espresso|"
    r"end[- ]to[- ]end|regression|robolectric) tests?|tests? (?:pass\w*|suites?|runs?)|"
    r"(?:with|by|using|through|via|and|the) tests|testing|lint\w*|"
    r"(?:the|a|green|passing|clean|release|debug|gradle) builds?(?! of)|"
    r"builds? (?:pass\w*|succeed\w*|is green|and)|"
    r"behaviou?rs?|regressions?|acceptance criteria|coverage|unchanged|"
    r"(?:new|existing|changed|updated) (?:screens?|features?|code|flows?)|"
    r"works? (?:as expected|correctly))\b)|"
    r"^\s*(?:add|write|run|keep|cover\w*)\s+(?:[\w-]+\s+){0,2}?"
    r"(?:tests\b(?=\s*(?:$|[.,;:]|(?:for|of|that|to|covering|and|which|on|in|so)\b))|"
    r"test\b(?=\s*(?:$|[.,;:]|(?:for|of|that|to|covering|which|on|in|so)\b)))|"
    r"^\s*(?:unit|ui|instrumented|integration|screenshot|end[- ]to[- ]end|regression) tests?\b",
    re.IGNORECASE)
FEATURE_STOP = frozenset({"a", "an", "the", "each", "every", "new", "one", "this", "that",
                          "our", "their", "your", "its", "show", "add", "build", "open",
                          "users", "user", "people", "person", "they", "we", "you", "on",
                          "in", "from", "to", "then", "and", "or", "when", "after"})
# Verbs and technology words that are not the name of a screen. A name made
# only of these ("Edit screen" in "Tap Save on the Edit screen", "Compose
# screen") is not a feature; these and FEATURE_STOP words are dropped from
# the front of every match ("Users Tap Garden screen" is "Garden screen").
FEATURE_GENERIC = frozenset({
    "tap", "click", "press", "edit", "create", "add", "build", "show", "open", "update",
    "delete", "remove", "save", "view", "make", "use", "select", "enter", "display", "see",
    "go", "navigate", "implement", "test", "verify", "close", "start", "keep", "change",
    "compose", "jetpack", "xml", "android", "kotlin", "material", "fragment", "activity",
    "ui", "app", "new", "main"})
# A screen named with capitalized words, such as "Garden screen".
NAMED_SCREEN = re.compile(r"\b((?:[A-Z][A-Za-z0-9]*)(?:[ -][A-Z][A-Za-z0-9]*){0,2}) "
                          r"(?:screen|page|tab)\b")
FOUNDATION_HINT = "select architecture modules gradle build scaffold"
UI_WORDS = re.compile(r"\b(?:screens?|show(?:s|n)?|display\w*|lists?|views?|see|taps?|buttons?|"
                      r"forms?|pages?|dashboards?|charts?|cards?|dialogs?|tabs?|menus?|"
                      r"widgets?|enter|edit|browse|search|select)\b", re.IGNORECASE)
KIND_HINTS = {"logic": "feature viewmodel", "ui": "compose screen ui state", "foundation": "",
              "verification": "unit tests ui tests build lint verification"}
# Plan task kind of each step kind. A verification step is recorded with the
# closest non-UI kind of the vibe-plan.v1 schema, `logic`, and its own title.
TASK_KIND = {"foundation": "foundation", "logic": "logic", "ui": "ui",
             "verification": "logic"}
TASK_VERB = {"foundation": "", "logic": "Implement the logic of",
             "ui": "Build the screen and state of",
             "verification": "Verify with unit tests, UI tests, build and lint"}
# Asked when a task's own query finds no agent.
FALLBACK_AGENT_QUERY = "android feature implementation planner"
OUT_PREFIX = re.compile(
    r"^(?:out of scope|out-of-scope|not in (?:the )?(?:mvp|first release|v1|scope)|"
    r"non[- ]goals?|later|post[- ]mvp|nice to have|excluded?|exclusions?)\s*[:\-]\s*(.+)$",
    re.IGNORECASE)
OUT_MARK = re.compile(r"\s*\((?:later|post[- ]mvp|v2|out of scope|not in (?:the )?mvp)\)\s*",
                      re.IGNORECASE)
AC_PREFIX = re.compile(r"^(?:ac|acceptance(?: criteria| criterion)?|done when|verify that)"
                       r"\s*[:\-]\s*(.+)$", re.IGNORECASE)
TITLE_SENTENCE = re.compile(r"^(?:please\s+)?(?:build|create|make|develop|design|write)\b"
                            r".*\b(?:app|application)\b", re.IGNORECASE)
TITLE_FEATURE = re.compile(r"\b(?:where|that lets|which lets|so that|that|which|with)\s+",
                           re.IGNORECASE)
EPIC_LINE = re.compile(r"^(?i:epic)\b\s*(?P<id>[A-Z][A-Z0-9]*-[A-Za-z0-9._-]+)?\s*[:\-]?\s*"
                       r"(?P<title>.*)$")
STORY_LINE = re.compile(r"^(?i:(?:user )?story)\b\s*(?P<id>[A-Z][A-Z0-9]*-[A-Za-z0-9._-]+)?\s*"
                        r"[:\-]?\s*(?P<title>.*)$")
EXPLICIT_REQ = re.compile(r"^(?P<id>REQ-\d{3,})\s*[:\-]\s*(?P<text>.+)$")
BULLET = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(?P<text>.+)$")
HEADING = re.compile(r"^(?P<level>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")
FIELD_LINE = re.compile(r"^(?P<key>depends on|dependencies|requirements|paths|allowed paths)"
                        r"\s*:\s*(?P<value>.*)$", re.IGNORECASE)
# A standalone label such as "Requirements:" or "Out of scope:": up to five
# words, a final colon and nothing after it. It names the lines that follow and
# is not itself a requirement.
LABEL_LINE = re.compile(r"^[A-Za-z][\w()/&'-]*(?:[ \t]+[\w()/&'-]+){0,4}[ \t]*:$")
SECTIONS = {
    "requirements": ("requirements", "features", "functional requirements", "scope",
                     "in scope", "mvp", "mvp scope", "user stories", "stories",
                     "must have", "must haves"),
    "out": ("out of scope", "out-of-scope", "non-goals", "non goals", "not in mvp",
            "not in scope", "later", "exclusions", "excluded", "post-mvp"),
    "criteria": ("acceptance criteria", "acceptance", "definition of done"),
    "decisions": ("decisions", "business decisions"),
}


class VibeError(Exception):
    """A request Vibe Mode refuses. `problems` lists every reason; no private path."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


class VibeUnavailable(VibeError):
    """A prerequisite for execution is missing (exit 3 on the command line)."""


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(data):
    if not isinstance(data, (bytes, bytearray)):
        data = json.dumps(data, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True).encode("ascii")
    return hashlib.sha256(data).hexdigest()


def _clean(text):
    return " ".join(str(text).split())[:MAX_TEXT]


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


# Intake: the raw brief
#
# Every input becomes the same raw brief: title, summary, requirements (text,
# criteria, MVP flag, epic key), epics (title, dependencies, requirement
# references, stories, allowed paths), out-of-scope items, scope-wide
# criteria and business decisions.

def _raw():
    return {"title": None, "summary": "", "requirements": [], "epics": [],
            "out_of_scope": [], "criteria": [], "decisions": []}


def _reviews(value, where, problems):
    """The mandatory review roles of a brief value; problems are appended."""
    if value is None:
        return []
    found = contracts.required_review_problems(value, True)
    if found:
        problems.extend("%s: %s" % (where, p) for p in found)
        return []
    return list(value)


def _requirement(text, epic=None, ident=None, criteria=(), mvp="in", reviews=()):
    text = _clean(text)
    marked = OUT_MARK.search(text)
    if marked:
        text, mvp = _clean(OUT_MARK.sub(" ", text)), "out"
    explicit = EXPLICIT_REQ.match(text)
    if explicit and ident is None:
        ident, text = explicit.group("id"), _clean(explicit.group("text"))
    return {"id": ident, "text": text, "criteria": [_clean(c) for c in criteria if _clean(c)],
            "mvp": mvp, "epic": epic, "reviews": list(reviews)}


def _epic(key, title, ident=None):
    return {"key": key, "id": ident, "title": _clean(title) or key, "depends_on": [],
            "requirement_refs": [], "stories": [], "allowed_paths": None}


def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _refs(value):
    return [r.strip() for r in re.split(r"[,;]", value) if r.strip()]


def _add_sentence(raw, sentence, epic, last):
    """Classify one prompt sentence; returns the requirement it created or `last`."""
    out = OUT_PREFIX.match(sentence)
    if out:
        raw["out_of_scope"].append(_clean(out.group(1)))
        return last
    criterion = AC_PREFIX.match(sentence)
    if criterion:
        (last["criteria"] if last else raw["criteria"]).append(_clean(criterion.group(1)))
        return last
    if (raw["title"] is None and not raw["requirements"] and TITLE_SENTENCE.match(sentence)
            and len(sentence.split()) <= 24):
        feature = TITLE_FEATURE.search(sentence)
        rest = sentence[feature.end():].strip() if feature else ""
        raw["title"] = _clean((sentence[:feature.start()] if feature else sentence).rstrip(". "))
        if len(rest.split()) < 2:
            return last
        sentence = rest[0].upper() + rest[1:]
    item = _requirement(sentence, epic)
    raw["requirements"].append(item)
    return item


def parse_prompt(text, raw=None):
    """The raw brief of a plain product prompt.

    Bullets and sentences become requirements; `Epic: <title>` lines start an
    epic for the lines that follow; `Out of scope: ...`, `Later: ...` and
    similar sentences are exclusions; `AC: ...` attaches a criterion to the
    requirement before it; an indented bullet is a criterion of the bullet
    above it; `(later)` marks a requirement as outside the MVP. A standalone
    label line such as `Requirements:` is skipped.
    """
    raw = raw or _raw()
    epic, last, top = None, None, None
    for line in str(text).splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        heading = EPIC_LINE.match(stripped)
        if heading and ":" in stripped[:40] and heading.group("title"):
            key = "epic-%d" % (len(raw["epics"]) + 1)
            raw["epics"].append(_epic(key, heading.group("title"), heading.group("id")))
            epic, last, top = key, None, None
            continue
        bullet = BULLET.match(line)
        if bullet:
            body = bullet.group("text").strip()
            if bullet.group("indent") and top is not None:
                top["criteria"].append(_clean(body))
                continue
            before = len(raw["requirements"])
            last = _add_sentence(raw, body, epic, last)
            top = raw["requirements"][-1] if len(raw["requirements"]) > before else None
            continue
        top = None
        if LABEL_LINE.match(stripped):
            continue
        for sentence in _sentences(stripped):
            last = _add_sentence(raw, sentence, epic, last)
    if not raw["requirements"] and raw["title"]:
        raw["requirements"].append(_requirement(raw["title"]))
    return raw


def _section(title):
    name = _key(title)
    for kind, names in SECTIONS.items():
        if name in {_key(n) for n in names}:
            return kind
    return None


def parse_markdown(text):
    """The raw brief of a Markdown brief.

    `# Title`; `## Requirements` (bullets, an indented bullet is a criterion);
    `## Out of scope`; `## Acceptance criteria`; `## Decisions` (bullets of
    `category: text`); `## Epic: <title>` or `## Epic EPIC-002: <title>` with
    `Depends on:`, `Requirements:` and `Paths:` lines, bullets for its
    requirements and `### Story: <title>` sections whose bullets are its
    criteria. A story outside an epic is a requirement of its own. Any other
    section is summary; when the brief has no requirement at all the summary
    is read as a prompt.
    """
    raw = _raw()
    summary = []
    kind, epic, story, top = "summary", None, None, None
    for line in str(text).splitlines():
        heading = HEADING.match(line.strip())
        if heading:
            title, level = heading.group("text").strip(), len(heading.group("level"))
            top = None
            if level == 1 and raw["title"] is None:
                raw["title"] = _clean(title)
                kind, epic, story = "summary", None, None
                continue
            epic_match = EPIC_LINE.match(title)
            story_match = STORY_LINE.match(title)
            if epic_match and title.lower().startswith("epic"):
                key = "epic-%d" % (len(raw["epics"]) + 1)
                raw["epics"].append(_epic(key, epic_match.group("title"), epic_match.group("id")))
                kind, epic, story = "epic", raw["epics"][-1], None
            elif story_match and re.match(r"^(?:user )?story\b", title, re.IGNORECASE):
                story = {"title": _clean(story_match.group("title")) or "Story", "text": "",
                         "criteria": [], "requirement_refs": []}
                if epic is not None and level > 2:
                    epic["stories"].append(story)
                else:
                    epic = None
                    raw["requirements"].append(_requirement(story["title"]))
                    story["requirement"] = raw["requirements"][-1]
                kind = "story"
            else:
                kind, epic, story = _section(title) or "summary", None, None
            continue
        stripped = line.strip()
        if not stripped:
            continue
        field = FIELD_LINE.match(stripped)
        if field and kind in ("epic", "story"):
            name, values = field.group("key").lower(), _refs(field.group("value"))
            if kind == "story" and name == "requirements":
                story["requirement_refs"] += values
            elif kind == "epic" and name in ("depends on", "dependencies"):
                epic["depends_on"] += values
            elif kind == "epic" and name == "requirements":
                epic["requirement_refs"] += values
            elif kind == "epic":
                epic["allowed_paths"] = (epic["allowed_paths"] or []) + values
            continue
        bullet = BULLET.match(line)
        # A short colon-ending line inside an epic or story is kept as its text.
        if not bullet and kind not in ("epic", "story") and LABEL_LINE.match(stripped):
            continue
        body = bullet.group("text").strip() if bullet else stripped
        nested = bool(bullet and bullet.group("indent"))
        if kind == "story":
            if bullet:
                target = story.get("requirement")
                (target["criteria"] if target else story["criteria"]).append(_clean(body))
            elif story.get("requirement"):
                requirement = story["requirement"]
                requirement["text"] = _clean(requirement["text"] + ". " + body)
            else:
                story["text"] = _clean(story["text"] + " " + body)
        elif kind in ("requirements", "epic"):
            owner = epic["key"] if kind == "epic" else None
            if bullet and nested and top is not None:
                top["criteria"].append(_clean(body))
            elif bullet:
                out = OUT_PREFIX.match(body)
                if out:
                    raw["out_of_scope"].append(_clean(out.group(1)))
                    top = None
                    continue
                raw["requirements"].append(_requirement(body, owner))
                top = raw["requirements"][-1]
            elif kind == "requirements":
                summary.append(stripped)
        elif kind == "out":
            raw["out_of_scope"].append(_clean(body))
        elif kind == "criteria":
            raw["criteria"].append(_clean(body))
        elif kind == "decisions":
            category, _, decision = body.partition(":")
            raw["decisions"].append({"category": category.strip(), "text": decision.strip()})
        else:
            summary.append(stripped)
    raw["summary"] = _clean(" ".join(summary))
    if not raw["requirements"] and not any(e["stories"] for e in raw["epics"]) and summary:
        parse_prompt("\n".join(summary), raw)
    return raw


def _texts(value, where, problems):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append("%s must be a list of text" % where)
        return []
    return [_clean(v) for v in value if _clean(v)]


def parse_json(data):
    """The raw brief of a JSON brief (see docs/vibe-mode.md for its keys)."""
    problems = []
    if not isinstance(data, dict):
        raise VibeError("the JSON brief must be an object")
    problems += ["the brief has unknown key %s" % k for k in sorted(set(data) - BRIEF_KEYS)]
    raw = _raw()
    for key in ("title", "summary"):
        if data.get(key) is not None and not isinstance(data[key], str):
            problems.append("the brief %s must be text" % key)
    raw["title"] = _clean(data["title"]) if isinstance(data.get("title"), str) else None
    raw["summary"] = _clean(data.get("summary") or "") if isinstance(
        data.get("summary"), str) else ""

    # DEC-13: a mandatory review comes from the accepted requirements, either
    # one requirement's `required_reviews` or the brief's own, which is the
    # review policy of every requirement in the brief.
    policy = _reviews(data.get("required_reviews"), "the brief required_reviews", problems)
    raw["reviews"] = list(policy)

    def requirement(item, where, epic=None):
        if isinstance(item, str):
            return _requirement(item, epic, reviews=policy)
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            problems.append("%s needs text" % where)
            return None
        problems.extend("%s has unknown key %s" % (where, k)
                        for k in sorted(set(item) - REQUIREMENT_KEYS))
        mvp = item.get("mvp", "in")
        if mvp not in ("in", "out"):
            problems.append("%s mvp must be in or out" % where)
            mvp = "in"
        ident = item.get("id")
        if ident is not None and not (isinstance(ident, str) and REQ_ID.match(ident)):
            problems.append("%s id must look like REQ-001" % where)
            ident = None
        own = _reviews(item.get("required_reviews"), where + " required_reviews", problems)
        return _requirement(item["text"], epic, ident,
                            _texts(item.get("acceptance_criteria"), where + " criteria",
                                   problems), mvp,
                            runtime.required_reviews({"requiredReviews": policy + own}))

    items = data.get("requirements") or []
    if not isinstance(items, list):
        problems.append("requirements must be a list")
        items = []
    for index, item in enumerate(items):
        found = requirement(item, "requirement %d" % (index + 1))
        if found:
            raw["requirements"].append(found)
    epics = data.get("epics") or []
    if not isinstance(epics, list):
        problems.append("epics must be a list")
        epics = []
    for index, item in enumerate(epics):
        where = "epic %d" % (index + 1)
        if not (isinstance(item, dict) and isinstance(item.get("title"), str)):
            problems.append("%s needs a title" % where)
            continue
        problems.extend("%s has unknown key %s" % (where, k) for k in sorted(set(item) - EPIC_KEYS))
        ident = item.get("id")
        if ident is not None and not (isinstance(ident, str) and contracts.IDENT.match(ident)):
            problems.append("%s id is not usable" % where)
            ident = None
        epic = _epic("epic-%d" % (index + 1), item["title"], ident)
        epic["depends_on"] = _texts(item.get("depends_on"), where + " depends_on", problems)
        epic["requirement_refs"] = _texts(item.get("requirement_ids"),
                                          where + " requirement_ids", problems)
        if item.get("allowed_paths") is not None:
            epic["allowed_paths"] = _texts(item["allowed_paths"], where + " allowed_paths",
                                           problems)
        for number, req in enumerate(item.get("requirements") or []):
            found = requirement(req, "%s requirement %d" % (where, number + 1), epic["key"])
            if found:
                raw["requirements"].append(found)
        for number, story in enumerate(item.get("stories") or []):
            at = "%s story %d" % (where, number + 1)
            if not (isinstance(story, dict) and isinstance(story.get("title"), str)):
                problems.append("%s needs a title" % at)
                continue
            problems.extend("%s has unknown key %s" % (at, k)
                            for k in sorted(set(story) - STORY_KEYS))
            epic["stories"].append({
                "title": _clean(story["title"]),
                "text": _clean(story.get("text") or "") if isinstance(
                    story.get("text"), (str, type(None))) else "",
                "criteria": _texts(story.get("acceptance_criteria"), at + " criteria", problems),
                "requirement_refs": _texts(story.get("requirement_ids"),
                                           at + " requirement_ids", problems)})
        raw["epics"].append(epic)
    raw["out_of_scope"] = _texts(data.get("out_of_scope"), "out_of_scope", problems)
    raw["criteria"] = _texts(data.get("acceptance_criteria"), "acceptance_criteria", problems)
    for index, item in enumerate(data.get("decisions") or []):
        if not (isinstance(item, dict) and isinstance(item.get("category"), str)
                and isinstance(item.get("text"), str)):
            problems.append("decision %d needs category and text" % (index + 1))
            continue
        raw["decisions"].append({"category": item["category"], "text": item["text"]})
    if isinstance(data.get("prompt"), str):
        parse_prompt(data["prompt"], raw)
    elif data.get("prompt") is not None:
        problems.append("the brief prompt must be text")
    if problems:
        raise VibeError(problems)
    return raw


def read_brief(path):
    """`(raw, source, sha256)` of a brief file: `.json` is JSON, anything else Markdown."""
    try:
        path = Path(path)
        if path.stat().st_size > MAX_BRIEF_BYTES:
            raise VibeError("the brief is too large")
        data = path.read_bytes()
        text = data.decode("utf-8")
    except OSError:
        raise VibeError("the brief cannot be read") from None
    except UnicodeDecodeError:
        raise VibeError("the brief is not UTF-8 text") from None
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads(text, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            raise VibeError("the brief is not valid JSON") from None
        return parse_json(parsed), "brief-json", _sha(data)
    return parse_markdown(text), "brief-markdown", _sha(data)


def read_prompt(text):
    """`(raw, source, sha256)` of a prompt string."""
    if not isinstance(text, str) or not text.strip():
        raise VibeError("the prompt is empty")
    if len(text.encode("utf-8")) > MAX_BRIEF_BYTES:
        raise VibeError("the prompt is too large")
    return parse_prompt(text), "prompt", _sha(text.encode("utf-8"))


def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


# Normalization (VM-02)

def _category(name):
    key = re.sub(r"[\s-]+", "_", str(name).strip().lower())
    return key if key in contracts.CLARIFICATION_CATEGORIES else None


def normalize(raw, previous=None):
    """Canonical requirements of a raw brief, with stable ids.

    `previous` is the requirements document of an earlier revision: a
    requirement whose text did not change keeps its id, and a new one never
    reuses the id of a removed one. Raises VibeError listing every problem.
    """
    problems = []
    items = [dict(r, criteria=list(r["criteria"])) for r in raw["requirements"]]
    epics = []
    for epic in raw["epics"]:
        stories = []
        for story in epic["stories"]:
            refs = list(story["requirement_refs"])
            if not refs:
                text = story["title"] + ((". " + story["text"]) if story["text"] else "")
                items.append(_requirement(text, epic["key"], criteria=story["criteria"],
                                          reviews=raw.get("reviews", ())))
                refs = [items[-1]]
            stories.append({"title": story["title"], "refs": refs})
        epics.append(dict(epic, stories=stories))
    items = [i for i in items if i["text"]]
    if len(items) > MAX_REQUIREMENTS:
        raise VibeError("the brief holds more than %d requirements" % MAX_REQUIREMENTS)
    old = {_key(r["text"]): r["id"] for r in (previous or {}).get("requirements", [])}
    # Every id any earlier revision issued, including removed ones, so a new
    # requirement never takes the id of one removed several amendments ago.
    used = {r["id"] for r in (previous or {}).get("requirements", [])}
    used |= {i for i in (previous or {}).get("issuedRequirementIds", []) if isinstance(i, str)}
    issued = set(used)
    explicit = [i["id"] for i in items if i["id"]]
    if len(set(explicit)) != len(explicit):
        problems.append("the brief repeats a requirement id")
    used |= set(explicit)
    numbers = [int(REQ_ID.match(i).group(1)) for i in used if REQ_ID.match(i)]
    following = max(numbers, default=0) + 1
    taken = set(explicit)
    epic_ids = [e["id"] for e in raw["epics"] if e["id"]]
    for ident in sorted({i for i in epic_ids if epic_ids.count(i) > 1}):
        problems.append("the brief repeats epic id %s" % ident)
    for item in items:
        if item["id"]:
            continue
        reuse = old.get(_key(item["text"]))
        if reuse and reuse not in taken:
            item["id"] = reuse
        else:
            item["id"] = "REQ-%03d" % following
            following += 1
        taken.add(item["id"])
    requirements = []
    for item in items:
        requirements.append({
            "id": item["id"], "text": item["text"], "mvp": item["mvp"],
            "acceptanceCriteria": [{"id": "%s-AC%d" % (item["id"], n + 1), "text": c}
                                   for n, c in enumerate(item["criteria"])],
            "epicKey": item["epic"],
            **({"requiredReviews": list(item["reviews"])} if item["reviews"] else {})})
    by_object = {id(i): i["id"] for i in items}
    known = {r["id"] for r in requirements}
    out_epics = []
    for epic in epics:
        refs = [r for r in epic["requirement_refs"]]
        for ref in refs:
            if ref not in known:
                problems.append("epic %s names unknown requirement %s" % (epic["title"], ref))
        members = [r["id"] for r in requirements if r["epicKey"] == epic["key"]]
        members += [r for r in refs if r in known and r not in members]
        stories = []
        for story in epic["stories"]:
            ids = []
            for ref in story["refs"]:
                ident = by_object.get(id(ref)) if isinstance(ref, dict) else ref
                if ident not in known:
                    problems.append("story %s names unknown requirement %s"
                                    % (story["title"], ident))
                    continue
                ids.append(ident)
                if ident not in members:
                    members.append(ident)
            stories.append({"title": story["title"], "requirementIds": ids})
        out_epics.append({"key": epic["key"], "id": epic["id"], "title": epic["title"],
                          "dependsOn": list(epic["depends_on"]), "requirementIds": members,
                          "stories": stories, "allowedPaths": epic["allowed_paths"]})
    decisions = []
    for decision in raw["decisions"]:
        category = _category(decision["category"])
        if category is None or not _clean(decision["text"]):
            problems.append("decision %r needs a known business category and text"
                            % _clean(decision["category"])[:40])
            continue
        decisions.append({"category": category, "text": _clean(decision["text"])})
    in_scope = [r["id"] for r in requirements if r["mvp"] == "in"]
    if not in_scope:
        problems.append("the brief names no requirement inside the MVP")
    if problems:
        raise VibeError(problems)
    return {
        "schemaVersion": SCHEMA_VERSION, "kind": "vibe-requirements",
        "title": raw["title"], "summary": raw["summary"], "requirements": requirements,
        "issuedRequirementIds": sorted(issued | known),
        "epics": out_epics, "outOfScope": list(raw["out_of_scope"]),
        "acceptanceCriteria": list(raw["criteria"]), "decisions": decisions,
        "mvp": {"inScope": in_scope,
                "outOfScope": [r["id"] for r in requirements if r["mvp"] == "out"]
                + list(raw["out_of_scope"])},
    }


def to_scope(requirements, decisions=(), tasks=None):
    """The business scope `clarification` reads: in-scope requirements only.

    `decisions` adds decisions (recorded answers); `tasks` maps a requirement
    id to the plan tasks that implement it.
    """
    out = [{"id": r["id"], "text": r["text"],
            "acceptance_criteria": [{"id": c["id"], "text": c["text"]}
                                    for c in r["acceptanceCriteria"]],
            **({"tasks": list(tasks.get(r["id"], []))} if tasks else {})}
           for r in requirements["requirements"] if r["mvp"] == "in"]
    excluded = list(requirements["outOfScope"]) + [
        "%s: %s" % (r["id"], r["text"]) for r in requirements["requirements"]
        if r["mvp"] == "out"]
    return {"requirements": out, "out_of_scope": excluded,
            "acceptance_criteria": list(requirements["acceptanceCriteria"]),
            "decisions": [dict(d) for d in requirements["decisions"]] + list(decisions)}


def bound_requirements(requirements, ledger):
    """The requirements document carrying the ledger's revision and digest."""
    out = dict(requirements)
    out.update(contracts.requirement_binding(ledger["requirementRevision"],
                                             ledger["requirementDigest"]))
    return out


# Intake profiles (VM-01)

def _choose_module(modules):
    usable = [m for m in modules if isinstance(m, dict) and isinstance(m.get("path"), str)
              and isinstance(m.get("directory"), str)]
    for module in usable:
        if module["path"] == ":app":
            return {"path": module["path"], "directory": module["directory"]}
    for module in usable:
        if module["path"] != ":":
            return {"path": module["path"], "directory": module["directory"]}
    if usable:
        return {"path": ":", "directory": "."}
    return dict(DEFAULT_MODULE)


def check_task_for(module):
    path = module["path"].rstrip(":")
    return "%s:%s" % (path, CHECK_SUFFIX)


def greenfield_profile(root, title):
    """A structured scope profile for a project that does not exist yet."""
    root = Path(root)
    gradle = any((root / n).is_file() for n in ("settings.gradle.kts", "settings.gradle",
                                                "build.gradle.kts", "build.gradle"))
    try:
        empty = not any(p.name != ".git" for p in root.iterdir())
    except OSError:
        empty = True
    notes = []
    if gradle:
        notes.append("the project root already holds a Gradle build; use --mode existing "
                     "to plan an enhancement of it")
    return {"projectMode": NEW, "appName": title or None, "platform": "android",
            "language": "kotlin", "uiToolkit": "jetpack-compose",
            "architecture": "layered, chosen with the android-select-architecture skill",
            "module": dict(DEFAULT_MODULE), "rootEmpty": empty, "gradleBuildPresent": gradle,
            "notes": notes}


def brownfield_profile(root, inspector=None):
    """The static profile of an existing Android project, combined for planning."""
    try:
        profile = (inspector or inspect_project.inspect)(str(root))
    except OSError:
        raise VibeError("the project could not be inspected") from None
    summary = orchestrator.profile_summary(profile)
    reasons = (profile.get("support") or {}).get("reasons") or []
    if "no-gradle-project" in reasons:
        raise VibeError("--mode existing needs an Android Gradle project at the project root; "
                        "use --mode new for a new app")
    module = _choose_module(profile.get("modules") or [])
    return {"projectMode": EXISTING, "support": summary.get("support"),
            "supportReasons": list(reasons), "gradleRoot": summary.get("gradleRoot"),
            "dsl": summary.get("dsl"), "modules": summary.get("modules", []),
            "module": module, "findings": len(profile.get("findings") or []),
            "notes": []}


# Clarification helpers (VM-05, VM-06)

def respondents(owner=DEFAULT_OWNER, delegates=()):
    """The respondent allowlist of a run: one owner and any delegated architects."""
    out = [{"id": owner, "role": clarification.OWNER}]
    out += [{"id": d, "role": clarification.DELEGATED_ARCHITECT} for d in delegates]
    try:
        clarification.normalize_respondents(out)
    except clarification.ClarificationError as exc:
        raise VibeError(exc.problems) from None
    return out


def _answer_text(question):
    answer = question.get("answer")
    if isinstance(answer, dict):
        option_id = answer.get("option_id") or ""
        text = _clean(answer.get("text") or "")
        label = next((o.get("label") for o in question.get("options") or []
                      if isinstance(o, dict) and o.get("option_id") == option_id), None)
        base = _clean(label or option_id)
        # An option-only answer stores the option's label (or option_id) as its
        # text, so the text alone is the answer; older ledgers may hold no text.
        if not text or text in (base, _clean(option_id)):
            return base
        if not base:
            return text
        return "%s %s" % (base, text)
    return _clean(answer or "")


def answered_decisions(ledger):
    """Recorded business answers as scope decisions for the orchestrated run."""
    return [{"category": q["category"], "text": _answer_text(q) or "answered",
             "question_ids": [q["question_id"]]}
            for q in ledger["questions"] if q["status"] == clarification.ANSWERED]


def answered_criteria(ledger):
    """`{requirement id: [criterion text]}` from answers to acceptance criteria questions."""
    out = {}
    for question in ledger["questions"]:
        if question["status"] != clarification.ANSWERED or \
                question["category"] != "acceptance_criteria_and_edge_cases":
            continue
        parts = [p.strip(" -*") for p in re.split(r"[\n;]+", _answer_text(question))]
        parts = [p for p in parts if p]
        for requirement_id in question["requirement_ids"]:
            out.setdefault(requirement_id, []).extend(parts)
    return out


def pending_questions(ledger):
    """Open questions, blocking first, with what a person needs to answer them."""
    found = sorted(clarification.open_questions(ledger),
                   key=lambda q: (not q["blocking"], q["question_id"]))
    return [{"question_id": q["question_id"], "blocking": q["blocking"],
             "category": q["category"], "question_text": q["question_text"],
             "reason": q["reason"], "impact": q["impact"],
             "requirement_ids": list(q["requirement_ids"]),
             "options": copy.deepcopy(q["options"]),
             "recommended_option": q["recommended_option"],
             "authorized_respondent": q["authorized_respondent"],
             "requirement_revision": q["requirement_revision"]} for q in found]


# Planning (VM-03, VM-07)

def _is_verification(text):
    return bool(VERIFICATION.search(text))


def _theme(text):
    themes = {t[0]: t for t in THEMES}
    for name in THEME_MATCH:
        _name, title, pattern, after, hint = themes[name]
        if name == "verification":
            if _is_verification(text):
                return name, title, after, hint
        elif pattern is None or re.search(pattern, text, re.IGNORECASE):
            return name, title, after, hint
    raise AssertionError("the core theme matches everything")


def _theme_info(name):
    """(title, after, hint) of a theme."""
    for theme, title, _pattern, after, hint in THEMES:
        if theme == name:
            return title, after, hint
    raise KeyError(name)


def _feature(text):
    """The first named screen of a requirement, such as "Garden screen", or None."""
    for match in NAMED_SCREEN.finditer(text):
        words = match.group(0).split(" ")
        while words[:-1] and (words[0].lower() in FEATURE_STOP
                              or words[0].lower() in FEATURE_GENERIC):
            words.pop(0)
        name = [w for part in words[:-1] for w in part.split("-")]
        if name and not all(w.lower() in FEATURE_GENERIC for w in name):
            return " ".join(words)
    return None


def order_epics(epics):
    """Epic ids in dependency order (Kahn's algorithm, ties by position).

    Raises VibeError naming the cycle when the dependencies are not a DAG, or
    an unknown dependency.
    """
    ids = [e["id"] for e in epics]
    by_id = {e["id"]: e for e in epics}
    problems = ["epic %s depends on unknown epic %s" % (e["id"], d)
                for e in epics for d in e["dependsOn"] if d not in by_id]
    problems += ["epic %s depends on itself" % e["id"] for e in epics if e["id"] in e["dependsOn"]]
    if problems:
        raise VibeError(problems)
    state, stack = {}, []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for dep in by_id[node]["dependsOn"]:
            if state.get(dep) == 1:
                cycle = stack[stack.index(dep):] + [dep]
                raise VibeError("epic dependencies form a cycle: %s" % " -> ".join(cycle))
            if dep not in state:
                visit(dep)
        stack.pop()
        state[node] = 2

    for node in ids:
        if node not in state:
            visit(node)
    position = {e: i for i, e in enumerate(ids)}
    remaining = {e: set(by_id[e]["dependsOn"]) for e in ids}
    order = []
    while remaining:
        ready = sorted((e for e, deps in remaining.items() if not deps), key=position.get)
        node = ready[0]
        order.append(node)
        del remaining[node]
        for deps in remaining.values():
            deps.discard(node)
    return order


class CapabilitySelector:
    """Ranks skills and agents for a task with `registry`, once per query."""

    def __init__(self, toolkit_root=TOOLKIT_ROOT, reg=None):
        self.cache = {}
        self.problem = None
        if reg is not None:
            self.registry = reg
            return
        try:
            self.registry = registry.Registry.from_root(toolkit_root)
        except (registry.RegistryError, OSError) as exc:
            self.registry = None
            self.problem = "the capability catalog is unavailable (%s)" % exc.__class__.__name__

    def select(self, query):
        if self.registry is None:
            return []
        if query in self.cache:
            return copy.deepcopy(self.cache[query])
        chosen = []
        for kind in ("skill", "agent"):
            for text in (query, FALLBACK_AGENT_QUERY) if kind == "agent" else (query,):
                result = self.registry.search(text, kind=kind, status="implemented", limit=5)
                row = next((r for r in result["results"] if r.get("installed")
                            and contracts.IDENT.match(r["id"])), None)
                if row is not None:
                    chosen.append({"kind": kind, "id": row["id"], "name": row["canonical_name"],
                                   "invocation": row.get("invocation") or None})
                    break
        self.cache[query] = chosen
        return copy.deepcopy(chosen)


def _words(text, limit=12):
    return " ".join(re.findall(r"[A-Za-z][A-Za-z0-9-]*", text)[:limit])


def build_plan(state, selector=None, now=None):
    """`(plan, traceability)` for the current requirements of a run.

    The run must have no open blocking question. Raises VibeError for an
    epic dependency cycle or an unknown reference.
    """
    ledger = state["clarification"]
    if clarification.waiting_for_input(ledger):
        raise VibeError("blocking clarification questions are open; answer them first")
    requirements = state["requirements"]
    selector = selector or CapabilitySelector()
    module = state["profile"]["module"]
    check = state["options"]["checkTask"]
    greenfield = state["projectMode"] == NEW
    in_scope = [r for r in requirements["requirements"] if r["mvp"] == "in"]
    extra = answered_criteria(ledger)
    criteria = {}
    for req in in_scope:
        found = [dict(c, source="brief") for c in req["acceptanceCriteria"]]
        found += [{"id": "%s-QA%d" % (req["id"], n + 1), "text": text, "source": "clarification"}
                  for n, text in enumerate(extra.get(req["id"], []))]
        criteria[req["id"]] = found
    by_req = {r["id"]: r for r in in_scope}
    epics, counter = [], {"epic": 0}
    taken = {e["id"] for e in requirements["epics"] if e["id"]}

    def epic_id():
        while True:
            counter["epic"] += 1
            ident = "EPIC-%03d" % counter["epic"]
            if ident not in taken:
                taken.add(ident)
                return ident

    if greenfield:
        epics.append({"id": epic_id(), "title": "Project foundation", "theme": "foundation",
                      "requirementIds": [r["id"] for r in in_scope], "dependsOn": [],
                      "stories": [{"title": "Set up the project foundation",
                                   "requirementIds": [r["id"] for r in in_scope],
                                   "foundation": True}],
                      "allowedPaths": [module["directory"], "build.gradle.kts",
                                       "settings.gradle.kts", "gradle"], "hint": FOUNDATION_HINT})
    foundation = epics[0]["id"] if greenfield else None
    placed = set()
    explicit = []
    # Epics left without an in-scope requirement (all excluded or removed) are
    # dropped; a dependency on one of them is dropped with it.
    dropped = set()
    for epic in requirements["epics"]:
        members = [r for r in epic["requirementIds"] if r in by_req and r not in placed]
        if not members:
            dropped.update(k for k in (epic["id"], epic["key"], _key(epic["title"])) if k)
            continue
        placed.update(members)
        covered = {r for s in epic["stories"] for r in s["requirementIds"]}
        stories = [{"title": s["title"], "requirementIds": [r for r in s["requirementIds"]
                                                            if r in members]}
                   for s in epic["stories"]]
        stories = [s for s in stories if s["requirementIds"]]
        stories += [{"title": by_req[r]["text"], "requirementIds": [r]}
                    for r in members if r not in covered]
        text = " ".join(by_req[r]["text"] for r in members)
        hint = _theme(epic["title"] + " " + text)[3]
        explicit.append({"id": epic["id"] or epic_id(), "title": epic["title"], "theme": "brief",
                         "requirementIds": members, "refs": list(epic["dependsOn"]),
                         "key": epic["key"], "stories": stories,
                         "allowedPaths": epic["allowedPaths"], "hint": hint})
    themed = {}
    in_scope_ids = [req["id"] for req in in_scope]
    for req in in_scope:
        if req["id"] in placed:
            continue
        name, title, after, hint = _theme(req["text"])
        themed.setdefault(name, {"title": title, "after": after, "hint": hint, "members": []})
        themed[name]["members"].append(req["id"])
    # Core requirements that name two or more different screens become one
    # epic per screen; the core requirements that name none stay in "Core
    # features". One screen or none keeps a single core epic.
    # A data requirement that names a screen ("The Garden screen persists the
    # selected plant") stays with that screen when the brief splits per screen.
    screen_of = {r: _feature(by_req[r]["text"]) for name in ("core", "data")
                 for r in themed.get(name, {}).get("members", [])}
    moved = []
    if len({f.lower() for f in screen_of.values() if f}) > 1 and "data" in themed:
        moved = [r for r in themed["data"]["members"] if screen_of[r]]
        if moved:
            core = _theme_info("core")
            themed.setdefault("core", {"title": core[0], "after": core[1], "hint": core[2],
                                       "members": []})
            themed["core"]["members"] += moved
            themed["data"]["members"] = [r for r in themed["data"]["members"]
                                         if r not in moved]
            if not themed["data"]["members"]:
                del themed["data"]
    groups = {name: [(info["title"], info["members"])] for name, info in themed.items()}
    if "core" in themed:
        features = {}
        for req_id in [r for r in in_scope_ids if r in themed["core"]["members"]]:
            feature = screen_of.get(req_id)
            key = feature.lower() if feature else None
            features.setdefault(key, [feature or themed["core"]["title"], []])[1].append(req_id)
        if len([k for k in features if k]) > 1:
            groups["core"] = [(title, members) for title, members in features.values()]
    for epic in explicit:
        epic["dependsOn"] = []
    resolver = {}
    for epic in explicit:
        resolver[epic["id"]] = epic["id"]
        resolver[epic["key"]] = epic["id"]
        resolver[_key(epic["title"])] = epic["id"]
    theme_ids = {}
    auto = []
    for name, _title, _pattern, _after, _hint in THEMES:
        if name not in themed:
            continue
        info = themed[name]
        theme_ids[name] = []
        for title, members in groups[name]:
            ident = epic_id()
            theme_ids[name].append(ident)
            hint = info["hint"]
            if any(r in moved for r in members):
                # A screen epic that took a data requirement keeps the data hint.
                hint = " ".join((hint, _theme_info("data")[2]))
            auto.append({"id": ident, "title": title, "theme": name,
                         "requirementIds": members, "after": info["after"],
                         "stories": [{"title": by_req[r]["text"], "requirementIds": [r]}
                                     for r in members],
                         "allowedPaths": None, "hint": hint})
    problems = []
    for epic in explicit:
        for ref in epic.pop("refs"):
            target = resolver.get(ref) or resolver.get(_key(ref))
            if target is None and (ref in dropped or _key(ref) in dropped):
                continue
            if target is None:
                problems.append("epic %s depends on unknown epic %s" % (epic["title"], ref))
            elif target not in epic["dependsOn"]:
                epic["dependsOn"].append(target)
        epic.pop("key")
        if foundation and foundation not in epic["dependsOn"]:
            epic["dependsOn"].insert(0, foundation)
    if problems:
        raise VibeError(problems)
    explicit_ids = [e["id"] for e in explicit]
    for epic in auto:
        deps = [foundation] if foundation else []
        deps += [i for t in epic.pop("after") if t != "foundation"
                 for i in theme_ids.get(t, []) if i != epic["id"]]
        if epic["theme"] == "verification":
            # Verification checks the work of every other epic of the brief.
            deps += explicit_ids
        epic["dependsOn"] = deps
    epics += explicit + auto
    order = order_epics(epics)
    by_epic = {e["id"]: e for e in epics}
    stories, tasks, story_no, task_no = [], [], 0, 0
    sinks = {}
    for epic_ident in order:
        epic = by_epic[epic_ident]
        paths = epic["allowedPaths"] or ["%s/src" % module["directory"].rstrip("/")
                                         if module["directory"] != "." else "src"]
        prerequisites = sorted({t for dep in epic["dependsOn"] for t in sinks.get(dep, [])})
        epic["storyIds"] = []
        epic_sinks = []
        for story in epic["stories"]:
            story_no += 1
            story_id = "STORY-%03d" % story_no
            epic["storyIds"].append(story_id)
            if story.get("foundation"):
                story_criteria = [{"id": "%s-AC1" % epic_ident, "text": FOUNDATION_CRITERION,
                                   "source": "engineering"}]
                kinds = ["foundation"]
            else:
                story_criteria = []
                for req in story["requirementIds"]:
                    story_criteria += [c for c in criteria[req]
                                       if c["id"] not in {s["id"] for s in story_criteria}]
                texts = [by_req[r]["text"] for r in story["requirementIds"]]
                text = " ".join(texts)
                if all(_is_verification(t) for t in texts + [story["title"]]):
                    kinds = ["verification"]
                else:
                    kinds = ["logic", "ui"] if UI_WORDS.search(text) else ["logic"]
            task_ids, previous = [], None
            for kind in kinds:
                task_no += 1
                task_id = "TASK-%03d" % task_no
                text = story["title"]
                verb = TASK_VERB[kind]
                query = " ".join(p for p in (_words(text), epic["hint"], KIND_HINTS[kind]) if p)
                deps = [previous] if previous else list(prerequisites)
                tasks.append({
                    "id": task_id, "epicId": epic_ident, "storyId": story_id,
                    "title": _clean("%s: %s" % (verb, text) if verb else text)[:200],
                    "kind": TASK_KIND[kind],
                    "dependencies": deps, "allowedPaths": list(paths),
                    "checks": [{"criterionId": c["id"], "task": check} for c in story_criteria],
                    "capabilities": selector.select(query)})
                task_ids.append(task_id)
                previous = task_id
            epic_sinks.append(previous)
            stories.append({"id": story_id, "epicId": epic_ident,
                            "title": _clean(story["title"])[:200],
                            "requirementIds": list(story["requirementIds"]),
                            "taskIds": task_ids, "criteria": story_criteria})
        sinks[epic_ident] = epic_sinks
    previous_plan = state.get("plan") or {}
    revision = max([previous_plan.get("planRevision", 0)]
                   + [h.get("planRevision", 0) for h in state.get("planHistory", [])]) + 1
    plan = {"schemaVersion": contracts.SCHEMA_VERSION, "kind": "vibe-plan",
            "runId": state["runId"], "planRevision": revision,
            "projectMode": state["projectMode"], "preset": state["preset"],
            "title": requirements.get("title") or None, "createdAt": now or utc_now(),
            "epicOrder": order,
            "epics": [{"id": e["id"], "title": _clean(e["title"])[:200], "theme": e["theme"],
                       "requirementIds": list(e["requirementIds"]),
                       "dependsOn": list(e["dependsOn"]), "storyIds": e["storyIds"]}
                      for e in (by_epic[i] for i in order)],
            "stories": stories, "tasks": tasks}
    plan.update(clarification.binding(ledger))
    problems = contracts.shape_problems("vibe-plan", plan)
    if problems:
        raise VibeError(["the plan does not have the vibe-plan shape: %s" % p
                         for p in problems[:5]])
    return plan, build_traceability(plan, requirements)


def build_traceability(plan, requirements):
    """The Requirement -> Epic -> Story -> Task -> Check trace of a plan."""
    checks, links = [], []
    number = 0
    check_ids = {}
    criterion_of = {}
    for task in plan["tasks"]:
        for check in task["checks"]:
            number += 1
            ident = "VC-%03d" % number
            check_ids.setdefault(task["id"], []).append(ident)
            criterion_of[ident] = check["criterionId"]
            checks.append({"id": ident, "taskId": task["id"], "criterionId": check["criterionId"],
                           "gradleTask": check["task"]})
    stories = {s["id"]: s for s in plan["stories"]}
    rows = []
    for req in requirements["requirements"]:
        epic_ids, story_ids, task_ids, req_checks = [], [], [], []
        if req["mvp"] == "in":
            for story in plan["stories"]:
                if req["id"] not in story["requirementIds"]:
                    continue
                story_ids.append(story["id"])
                if story["epicId"] not in epic_ids:
                    epic_ids.append(story["epicId"])
                for task_id in story["taskIds"]:
                    task_ids.append(task_id)
                    # Only a check of one of this requirement's own criteria
                    # (brief or clarification) covers it; an engineering
                    # check such as the greenfield foundation one does not.
                    found = [c for c in check_ids.get(task_id, [])
                             if criterion_of[c].startswith(req["id"] + "-")]
                    req_checks += found
                    for check_id in found or [None]:
                        links.append({"requirementId": req["id"], "epicId": story["epicId"],
                                      "storyId": story["id"], "taskId": task_id,
                                      "checkId": check_id})
        rows.append({"id": req["id"], "text": req["text"], "mvp": req["mvp"],
                     "epicIds": epic_ids, "storyIds": story_ids, "taskIds": task_ids,
                     "checkIds": req_checks, "covered": bool(req_checks)})
    trace = {"schemaVersion": contracts.SCHEMA_VERSION, "kind": "requirements-traceability",
             "runId": plan["runId"], "planRevision": plan["planRevision"],
             "requirements": rows, "links": links, "checks": checks}
    trace.update(contracts.requirement_binding(plan["requirementRevision"],
                                               plan["requirementDigest"]))
    coverage, problems = _coverage(trace, plan, stories)
    trace["coverage"], trace["problems"] = coverage, problems
    return trace


def _coverage(trace, plan, stories):
    known_reqs = {r["id"] for r in trace["requirements"]}
    in_scope = [r for r in trace["requirements"] if r["mvp"] == "in"]
    uncovered = [r["id"] for r in in_scope if not r["covered"]]
    orphans = sorted(t["id"] for t in plan["tasks"]
                     if t["storyId"] not in stories
                     or t["id"] not in stories[t["storyId"]]["taskIds"]
                     or not set(stories[t["storyId"]]["requirementIds"]) & known_reqs)
    without = sorted(t["id"] for t in plan["tasks"] if not t["checks"])
    empty = sorted(s["id"] for s in plan["stories"] if not s["taskIds"])
    problems = ["requirement %s has no verification check; give it acceptance criteria "
                "(answer its clarification question or amend the brief)" % r for r in uncovered]
    problems += ["task %s is an orphan: no story links it to a requirement" % t for t in orphans]
    problems += ["task %s has no verification check" % t for t in without]
    problems += ["story %s has no task" % s for s in empty]
    coverage = {"requirements": len(in_scope), "covered": len(in_scope) - len(uncovered),
                "uncovered": uncovered, "orphanTasks": orphans, "tasksWithoutChecks": without,
                "storiesWithoutTasks": empty}
    return coverage, problems


def traceability_problems(trace, plan=None):
    """Problems of a traceability document: shape, references, orphans and gaps.

    With `plan`, the trace must also describe that plan and its binding.
    """
    found = contracts.shape_problems("requirements-traceability", trace)
    if found:
        return found
    if plan is not None:
        if plan.get("planRevision") != trace["planRevision"] or contracts.\
                requirement_binding_problems(trace, contracts.requirement_binding(
                    plan.get("requirementRevision"), plan.get("requirementDigest"))):
            return ["the traceability does not describe the current plan"]
        stories = {s["id"]: s for s in plan["stories"]}
        coverage, problems = _coverage(trace, plan, stories)
        found += problems
        tasks = {t["id"] for t in plan["tasks"]}
        found += ["link names unknown task %s" % link["taskId"] for link in trace["links"]
                  if link["taskId"] not in tasks]
        found += ["link names unknown story %s" % link["storyId"] for link in trace["links"]
                  if link["storyId"] not in stories]
        return sorted(set(found), key=found.index)
    return list(trace["problems"])


def plan_is_current(state):
    plan = state.get("plan")
    if not plan:
        return False
    return not contracts.requirement_binding_problems(
        plan, clarification.binding(state["clarification"]))


def orchestrator_plan(state, binder=None):
    """The orchestrator plan (version 1) of the current Vibe Mode plan.

    The registry's suggestions of each task travel as `suggestedCapabilities`,
    never as goal prose. With a `registry.CapabilityBinder` they are validated
    against the wiring catalog for the implementer role: a suggested agent
    that resolves and can return an implementer's result becomes the task's
    `specialist`, and a suggested skill routed to the effective specialist is
    selected in `skills`. Without a binder nothing is selected and each
    session gets its role's own specialist when the orchestrator has a binder.
    """
    plan = state["plan"]
    stories = {s["id"]: s for s in plan["stories"]}
    role = runtime.ROLES["implementer"]
    required = {r["id"]: r.get("requiredReviews") or []
                for r in (state.get("requirements") or {}).get("requirements", [])}
    tasks = []
    for task in plan["tasks"]:
        story = stories[task["storyId"]]
        goal = "%s. Requirements: %s. Acceptance criteria: %s." % (
            task["title"], ", ".join(story["requirementIds"]),
            " | ".join("%s: %s" % (c["id"], c["text"]) for c in story["criteria"]) or "none")
        out = {"id": task["id"], "title": task["title"], "goal": goal,
               "allowedPaths": list(task["allowedPaths"]),
               "dependencies": list(task["dependencies"]),
               "checks": [dict(c) for c in task["checks"]]}
        suggested = [{"kind": c["kind"], "name": c["name"]} for c in task["capabilities"]]
        if suggested:
            out["suggestedCapabilities"] = suggested
        reviews = runtime.required_reviews({"requiredReviews": [
            r for ident in story["requirementIds"] for r in required.get(ident, [])]})
        if reviews:
            out["requiredReviews"] = reviews
        if binder is not None and suggested:
            selection = binder.select(suggested, role["capability"], role["outputKinds"])
            if selection["specialist"]:
                out["specialist"] = selection["specialist"]
            if selection["skills"]:
                out["skills"] = list(selection["skills"])
        tasks.append(out)
    return {"version": 1, "workflow": "start-app" if state["projectMode"] == NEW else "feature",
            "title": plan["title"] or "Vibe Mode run %s" % state["runId"], "tasks": tasks}


def capability_binder(root, toolkit_root=TOOLKIT_ROOT):
    """The capability binder of the toolkit for a project, or None when the
    catalog cannot be loaded; packs count as enabled only when the project's
    pack state says so."""
    try:
        return registry.CapabilityBinder.from_root(
            toolkit_root, registry.project_enabled_packs(root))
    except (registry.RegistryError, OSError):
        return None


def orchestration_scope(state):
    """The business scope of the orchestrated run: answers as decisions, tasks per requirement."""
    tasks = {}
    stories = {s["id"]: s for s in state["plan"]["stories"]}
    for task in state["plan"]["tasks"]:
        for req in stories[task["storyId"]]["requirementIds"]:
            tasks.setdefault(req, []).append(task["id"])
    requirements = copy.deepcopy(state["requirements"])
    extra = answered_criteria(state["clarification"])
    for req in requirements["requirements"]:
        req["acceptanceCriteria"] += [{"id": "%s-QA%d" % (req["id"], n + 1), "text": t}
                                      for n, t in enumerate(extra.get(req["id"], []))]
    return to_scope(requirements, answered_decisions(state["clarification"]), tasks)


# Persistence

def _write_json(path, data):
    checkpoint.atomic_write_json(path, data)


def save(run_dir, state):
    """Seal and save the state with its requirements, plan and trace files."""
    run_dir = Path(run_dir)
    state["seq"] = state.get("seq", 0) + 1
    state["updatedAt"] = utc_now()
    state.pop(checkpoint.SEAL, None)
    state[checkpoint.SEAL] = checkpoint.seal_digest(state)
    _write_json(run_dir / REQUIREMENTS_FILE, state["requirements"])
    if state.get("plan"):
        _write_json(run_dir / PLAN_FILE, state["plan"])
        _write_json(run_dir / TRACE_FILE, state["traceability"])
    _write_json(run_dir / STATE_FILE, state)


def load(run_dir):
    """The sealed state of a run directory; VibeError when it is missing or damaged."""
    path = Path(run_dir) / STATE_FILE
    if not path.is_file():
        raise VibeError("no Vibe Mode run in that directory")
    try:
        state = checkpoint.read_json(path)
    except checkpoint.CheckpointError:
        raise VibeError("the run state cannot be read") from None
    problems = checkpoint.check_seal(state)
    if not problems and state.get("kind") != "vibe-run":
        problems = ["the state is not a Vibe Mode run"]
    if not problems:
        problems = checkpoint.clarification_problems(state)
    if problems:
        raise VibeError("the run state is damaged: %s" % "; ".join(problems))
    return state


def _stale_plan(run_dir, state, reason, now):
    """Move the current plan to the history and its files to `stale/`."""
    plan = state.get("plan")
    if not plan:
        return None
    entry = {"planRevision": plan["planRevision"],
             "requirementRevision": plan["requirementRevision"],
             "requirementDigest": plan["requirementDigest"], "invalidatedAt": now,
             "reason": reason}
    state.setdefault("planHistory", []).append(entry)
    target = Path(run_dir) / STALE_DIR
    target.mkdir(exist_ok=True)
    for name in (PLAN_FILE, TRACE_FILE):
        source = Path(run_dir) / name
        if source.is_file():
            os.replace(source, target / ("r%d.%s" % (plan["planRevision"], name)))
    state["plan"], state["traceability"] = None, None
    execution = state.get("execution")
    if execution and not execution.get("superseded"):
        execution["superseded"] = True
        entry["supersededOrchestratorRun"] = execution.get("orchestratorRunId")
    return entry


# Recording

class _Recording:
    """The recorder of a run. A failure is noted in the state, never raised."""

    def __init__(self, run_dir, state, enabled=True):
        self.state = state
        self.rec = None
        if not enabled:
            return
        try:
            self.rec = recorder.RunRecorder(Path(run_dir) / recorder.DIRECTORY, state["runId"])
        except (OSError, recorder.RecorderError) as exc:
            self.problem(exc)

    def problem(self, exc):
        problems = self.state.setdefault("recordingProblems", [])
        text = "%s while recording" % exc.__class__.__name__
        if len(problems) < 20 and text not in problems:
            problems.append(text)

    def event(self, event_type, **fields):
        if self.rec is None:
            return None
        fields.setdefault("actor", ACTOR)
        ledger = self.state.get("clarification")
        if ledger and "requirement_revision" not in fields:
            fields["requirement_revision"] = ledger["requirementRevision"]
        try:
            return self.rec.record(event_type, **fields)
        except (OSError, recorder.RecorderError) as exc:
            self.problem(exc)
            return None

    def transition(self, label):
        state = self.state
        payload = {"label": label, "runState": state["state"], "checkpointSeq": state["seq"]}
        if state.get("stopReason"):
            payload["stopReason"] = state["stopReason"]
        self.event("run_transition", status=label if contracts.OUTCOME.match(label) else None,
                   payload=payload, key="transition:%s:%d" % (label, state["seq"]))

    def clarifications(self):
        ledger = self.state.get("clarification")
        if not ledger:
            return
        for entry in ledger.get("history") or []:
            name = entry.get("event", "")
            kind = name if name in ("requirements_revised", "engineering_decision") \
                else "clarification_%s" % name
            if kind not in contracts.RUN_EVENT_STREAMS:
                continue
            snapshot = entry.get("snapshot") or {}
            payload = {k: v for k, v in entry.items() if k not in ("snapshot", "seq")}
            payload["ledgerSeq"] = entry.get("seq")
            payload.update({k: snapshot[k] for k in (
                "category", "source_of_ambiguity", "question_text", "reason", "impact",
                "blocking", "status", "authorized_respondent", "answered_by",
                "respondent_role", "answer", "answer_timestamp", "answer_revision",
                "affected_tasks", "affected_verification_criteria", "requirement_ids")
                if k in snapshot})
            actor = snapshot.get("answered_by") if name == "answered" else None
            status = snapshot.get("status") if snapshot else None
            self.event(kind, actor=actor or CLARIFICATION_ACTOR,
                       status=status if contracts.OUTCOME.match(status or "") else "recorded",
                       requirement_revision=entry.get("requirementRevision"),
                       correlation_id=recorder.correlation(entry.get("questionId") or "ledger"),
                       payload=payload, key="clarification:%s" % entry.get("seq"))

    def summary(self):
        if self.rec is None:
            return
        try:
            self.rec.write_summary()
        except (OSError, recorder.RecorderError) as exc:
            self.problem(exc)

    def watermark(self):
        if self.rec is not None:
            self.state["recording"] = self.rec.watermark()


def _commit(run_dir, state, rec, label):
    """Save the state and record its transition and pending clarification events."""
    rec.watermark()
    save(run_dir, state)
    rec.transition(label)
    rec.clarifications()
    rec.summary()


# The run

def new_run_id(seed):
    digest = hashlib.sha256(("%s\0%d" % (seed, time.time_ns())).encode("utf-8"))
    return "VIBE-" + digest.hexdigest()[:12]


def run_dir_problem(run_dir, root):
    """Why `run_dir` cannot hold a new run, or None. It must lie outside the project."""
    try:
        resolved, project = Path(run_dir).resolve(), Path(root).resolve()
    except (OSError, RuntimeError):
        return "the run directory cannot be resolved"
    if resolved == project or resolved.is_relative_to(project):
        return "the run directory must lie outside the project root"
    if resolved.exists():
        if not resolved.is_dir():
            return "the run directory exists and is not a directory"
        if any(resolved.iterdir()):
            return "the run directory is not empty"
    return None


def intake(*, root, mode, prompt=None, brief=None, inspector=None):
    """`(raw, source, sha256, profile)`: one of a prompt or a brief file, and the profile."""
    if mode not in PROJECT_MODES:
        raise VibeError("the project mode must be new or existing")
    if (prompt is None) == (brief is None):
        raise VibeError("give either a prompt or a brief")
    raw, source, digest = read_prompt(prompt) if prompt is not None else read_brief(brief)
    profile = brownfield_profile(root, inspector) if mode == EXISTING else \
        greenfield_profile(root, raw["title"])
    return raw, source, digest, profile


def _new_state(run_id, *, root, mode, preset, requirements, ledger, profile, source, digest,
               check_task, now):
    module = profile["module"]
    return {
        "schemaVersion": SCHEMA_VERSION, "kind": "vibe-run", "runId": run_id,
        "state": WAITING_FOR_INPUT, "stopReason": "", "seq": 0,
        "projectMode": mode, "preset": preset, "rootDigest": orchestrator.root_digest(root),
        "createdAt": now, "updatedAt": now,
        "input": {"source": source, "sha256": digest},
        "profile": profile,
        "options": {"checkTask": check_task or check_task_for(module)},
        "requirements": bound_requirements(requirements, ledger),
        "clarification": ledger, "plan": None, "traceability": None, "planHistory": [],
        "execution": None, "recordingProblems": [], "capabilityNotes": [],
    }


def _waiting_reason(ledger):
    waiting = clarification.open_questions(ledger, blocking_only=True)
    if waiting:
        return ("waiting for input: answer clarification %s at requirement revision %d with "
                "aat vibe answer, then aat vibe resume" % (
                    ", ".join(q["question_id"] for q in waiting), ledger["requirementRevision"]))
    return ("the blocking questions are answered; run aat vibe resume to plan at requirement "
            "revision %d" % ledger["requirementRevision"])


def _plan(run_dir, state, rec, selector, now, label="planned"):
    plan, trace = build_plan(state, selector, now)
    state["plan"], state["traceability"] = plan, trace
    state["state"] = PLANNED
    state["stopReason"] = "" if not trace["problems"] else (
        "the plan has %d traceability problem(s) and cannot be executed: %s"
        % (len(trace["problems"]), trace["problems"][0]))
    if selector.problem and selector.problem not in state["capabilityNotes"]:
        state["capabilityNotes"].append(selector.problem)
    rec.event("plan_created", status="planned", key="plan:%d" % plan["planRevision"],
              payload={"planRevision": plan["planRevision"], "epicOrder": plan["epicOrder"],
                       "epics": [{"id": e["id"], "title": e["title"], "theme": e["theme"],
                                  "dependsOn": e["dependsOn"],
                                  "requirementIds": e["requirementIds"]}
                                 for e in plan["epics"]],
                       "stories": len(plan["stories"]), "tasks": len(plan["tasks"]),
                       "capabilities": {t["id"]: [c["name"] for c in t["capabilities"]]
                                        for t in plan["tasks"]},
                       "coverage": trace["coverage"], "problems": trace["problems"],
                       "requirementDigest": plan["requirementDigest"]})
    _commit(run_dir, state, rec, label)
    return state


def start(*, root, run_dir, mode, prompt=None, brief=None, preset="standard",
          owner=DEFAULT_OWNER, delegates=(), execute=False, check_task=None,
          runtime_impl=None, runner_factory=None, selector=None, inspector=None,
          recording=True, run_id=None, now=None):
    """Start a Vibe Mode run and return its state.

    The run asks its business questions first. With a blocking one open it
    stops in `waiting_for_input`; otherwise it is planned and, with
    `execute`, run through the orchestrator.
    """
    now = now or utc_now()
    if preset not in PRESETS:
        raise VibeError("the preset must be one of %s" % ", ".join(PRESETS))
    problem = run_dir_problem(run_dir, root)
    if problem:
        raise VibeError(problem)
    allow = respondents(owner, delegates)
    raw, source, digest, profile = intake(root=root, mode=mode, prompt=prompt, brief=brief,
                                          inspector=inspector)
    requirements = normalize(raw)
    if run_id is not None and not RUN_ID.match(run_id):
        raise VibeError("the run id must look like VIBE-<12 hex digits>")
    run_id = run_id or new_run_id(digest + mode + preset)
    try:
        ledger = clarification.open_ledger(run_id, to_scope(requirements), allow, now=now)
    except clarification.ClarificationError as exc:
        raise VibeError(["clarification refused: %s" % p for p in exc.problems]) from None
    state = _new_state(run_id, root=root, mode=mode, preset=preset, requirements=requirements,
                       ledger=ledger, profile=profile, source=source, digest=digest,
                       check_task=check_task, now=now)
    Path(run_dir).mkdir(parents=True, exist_ok=True)
    rec = _Recording(run_dir, state, recording)
    rec.event("run_started", status="started", key="run-started", payload={
        "kind": "vibe", "projectMode": mode, "preset": preset, "inputSource": source,
        "inputSha256": digest, "requirements": len(requirements["requirements"]),
        "inScope": requirements["mvp"]["inScope"], "outOfScope": len(
            requirements["mvp"]["outOfScope"]), "explicitEpics": len(requirements["epics"]),
        "respondents": [{"id": a["id"], "role": a["role"]} for a in allow]})
    rec.event("intake_recorded", status="recorded", key="intake", payload={
        "projectMode": mode, "profile": profile, "title": requirements.get("title"),
        "requirements": [{"id": r["id"], "text": r["text"], "mvp": r["mvp"],
                          "criteria": len(r["acceptanceCriteria"])}
                         for r in requirements["requirements"]],
        "outOfScope": requirements["outOfScope"]})
    if clarification.waiting_for_input(ledger):
        state["stopReason"] = _waiting_reason(ledger)
        _commit(run_dir, state, rec, "waiting_for_input")
        return state
    _plan(run_dir, state, rec, selector or CapabilitySelector(), now)
    if execute:
        return _execute(run_dir, state, rec, root=root, runtime_impl=runtime_impl,
                        runner_factory=runner_factory)
    return state


def preview(*, root, mode, prompt=None, brief=None, preset="standard", owner=DEFAULT_OWNER,
            delegates=(), check_task=None, selector=None, inspector=None, now=None):
    """What `start` would ask and plan, without writing anything."""
    now = now or utc_now()
    if preset not in PRESETS:
        raise VibeError("the preset must be one of %s" % ", ".join(PRESETS))
    allow = respondents(owner, delegates)
    raw, source, digest, profile = intake(root=root, mode=mode, prompt=prompt, brief=brief,
                                          inspector=inspector)
    requirements = normalize(raw)
    try:
        ledger = clarification.open_ledger(PREVIEW_RUN_ID, to_scope(requirements), allow,
                                           now=now)
    except clarification.ClarificationError as exc:
        raise VibeError(["clarification refused: %s" % p for p in exc.problems]) from None
    state = _new_state(PREVIEW_RUN_ID, root=root, mode=mode, preset=preset,
                       requirements=requirements, ledger=ledger, profile=profile, source=source,
                       digest=digest, check_task=check_task, now=now)
    if clarification.waiting_for_input(ledger):
        state["stopReason"] = _waiting_reason(ledger)
    else:
        state["plan"], state["traceability"] = build_plan(state, selector or
                                                          CapabilitySelector(), now)
        state["state"] = PLANNED
    return state


def answer(run_dir, answers, *, respondent, role, revision=None, recording=True, now=None):
    """Record answers from the owner or a delegated architect, all or none.

    `answers` is a list of `{"question_id", "answer"}` (text or
    `{"option_id", "text"}`) or `{"question_id", "option_id", "text"}`. An
    option answer names one of the question's options; without text it is
    stored with the option's label as its text. The respondent must be on
    the run's allowlist in the role given; an identity naming the toolkit, a
    worker or another automated actor is refused. With `revision`, the answers are refused when
    the requirements moved on since that revision. A plan made before the
    answers is invalidated and the run moves to `replan_required`.
    """
    now = now or utc_now()
    state = load(run_dir)
    rec = _Recording(run_dir, state, recording)
    if state["state"] in (COMPLETED, FAILED):
        raise VibeError("the run is %s; amend the requirements to plan again" % state["state"])
    ledger = state["clarification"]
    if revision is not None and revision != ledger["requirementRevision"]:
        raise VibeError("the answers were given for requirement revision %d, but the run is at "
                        "revision %d; read the questions again with aat vibe status"
                        % (revision, ledger["requirementRevision"]))
    if not isinstance(answers, list) or not answers:
        raise VibeError("no answer was given")
    submissions = []
    for item in answers:
        if isinstance(item, dict) and "answer" not in item and "option_id" in item \
                and set(item) <= {"question_id", "option_id", "text"}:
            item = {"question_id": item.get("question_id"),
                    "answer": {k: item[k] for k in ("option_id", "text") if k in item}}
        if not (isinstance(item, dict) and set(item) <= {"question_id", "answer"}
                and "question_id" in item and "answer" in item):
            raise VibeError("each answer needs question_id and either answer or option_id")
        submissions.append({"question_id": item["question_id"], "answer": item["answer"],
                            "answered_by": respondent, "respondent_role": role,
                            "requirement_revision": ledger["requirementRevision"],
                            "requirement_digest": ledger["requirementDigest"]})
    try:
        updated, invalidation = clarification.apply_answers(ledger, submissions, now=now)
    except clarification.ClarificationError as exc:
        rec.event("clarification_answer_refused", actor=CLARIFICATION_ACTOR, status="refused",
                  payload={"reasons": list(exc.problems), "respondent": str(respondent)[:160],
                           "role": str(role)[:40],
                           "questionIds": [str(s["question_id"])[:64] for s in submissions]})
        rec.summary()
        raise VibeError(["answer refused: %s" % p for p in exc.problems]) from None
    state["clarification"] = updated
    state["requirements"] = bound_requirements(state["requirements"], updated)
    label = "answered"
    if state.get("plan"):
        _stale_plan(run_dir, state, "answers recorded at requirement revision %d"
                    % updated["requirementRevision"], now)
        rec.event("plan_invalidated", status="invalidated",
                  key="plan-invalidated:%d" % state["planHistory"][-1]["planRevision"],
                  payload=dict(state["planHistory"][-1], invalidation={
                      "tasks": invalidation["tasks"], "criteria": invalidation["criteria"],
                      "questions": invalidation["questions"]}))
    if clarification.waiting_for_input(updated):
        state["state"], state["stopReason"] = WAITING_FOR_INPUT, _waiting_reason(updated)
    elif state["state"] == WAITING_FOR_INPUT and not state["planHistory"]:
        state["stopReason"] = _waiting_reason(updated)
    else:
        state["state"] = REPLAN_REQUIRED
        state["stopReason"] = ("answers moved the requirements to revision %d; the plan is "
                               "stale; run aat vibe resume to plan again"
                               % updated["requirementRevision"])
    _commit(run_dir, state, rec, label)
    return state


def amend(run_dir, *, prompt=None, brief=None, add=(), remove=(), out_of_scope=(),
          recording=True, now=None):
    """Apply a requirement or scope change and return `(state, changed)`.

    A new prompt or brief replaces the requirements; `add`, `remove` and
    `out_of_scope` edit the current ones. Requirements whose text did not
    change keep their ids. The clarification ledger moves to the next
    requirement revision, questions about changed requirements lose their
    standing, new questions are asked, the current plan is invalidated and
    the run moves to `replan_required` (or `waiting_for_input`).
    """
    now = now or utc_now()
    state = load(run_dir)
    rec = _Recording(run_dir, state, recording)
    current = state["requirements"]
    if prompt is not None or brief is not None:
        raw = read_prompt(prompt)[0] if prompt is not None else read_brief(brief)[0]
    else:
        if not (add or remove or out_of_scope):
            raise VibeError("the amendment changes nothing; give --prompt, --brief, "
                            "--add-requirement, --remove-requirement or --out-of-scope")
        known = {r["id"] for r in current["requirements"]}
        unknown = sorted(set(remove) - known)
        if unknown:
            raise VibeError("unknown requirement %s" % ", ".join(unknown))
        raw = _raw()
        raw["title"], raw["summary"] = current.get("title"), current.get("summary", "")
        for req in current["requirements"]:
            if req["id"] in remove:
                continue
            raw["requirements"].append(_requirement(
                req["text"], req.get("epicKey"), req["id"],
                [c["text"] for c in req["acceptanceCriteria"]], req["mvp"],
                req.get("requiredReviews") or ()))
        for text in add:
            raw["requirements"].append(_requirement(text))
        for epic in current["epics"]:
            refs = [r for r in epic["requirementIds"] if r not in remove]
            raw["epics"].append({"key": epic["key"], "id": epic["id"], "title": epic["title"],
                                 "depends_on": list(epic["dependsOn"]),
                                 "requirement_refs": [r for r in refs if not any(
                                     q["id"] == r and q.get("epicKey") == epic["key"]
                                     for q in current["requirements"])],
                                 "stories": [{"title": s["title"], "text": "", "criteria": [],
                                              "requirement_refs": [r for r in s["requirementIds"]
                                                                   if r not in remove]}
                                             for s in epic["stories"]
                                             if [r for r in s["requirementIds"]
                                                 if r not in remove]],
                                 "allowed_paths": epic["allowedPaths"]})
        raw["out_of_scope"] = list(current["outOfScope"]) + [_clean(t) for t in out_of_scope]
        raw["criteria"] = list(current["acceptanceCriteria"])
        raw["decisions"] = [dict(d) for d in current["decisions"]]
    requirements = normalize(raw, previous=current)
    try:
        ledger, invalidation = clarification.revise_requirements(
            state["clarification"], to_scope(requirements), now=now)
    except clarification.ClarificationError as exc:
        raise VibeError(["requirement revision refused: %s" % p for p in exc.problems]) from None
    if invalidation is None:
        return state, False
    state["clarification"] = ledger
    state["requirements"] = bound_requirements(requirements, ledger)
    entry = _stale_plan(run_dir, state, "requirements amended to revision %d"
                        % ledger["requirementRevision"], now)
    if entry is not None:
        rec.event("plan_invalidated", status="invalidated",
                  key="plan-invalidated:%d" % entry["planRevision"],
                  payload=dict(entry, invalidation={
                      "changedRequirements": invalidation.get("changedRequirements", []),
                      "tasks": invalidation["tasks"], "criteria": invalidation["criteria"]}))
    if clarification.waiting_for_input(ledger):
        state["state"], state["stopReason"] = WAITING_FOR_INPUT, _waiting_reason(ledger)
    else:
        state["state"] = REPLAN_REQUIRED
        state["stopReason"] = ("requirements amended to revision %d (%s changed); run aat vibe "
                               "resume to plan again" % (
                                   ledger["requirementRevision"],
                                   ", ".join(invalidation.get("changedRequirements", [])) or
                                   "scope"))
    _commit(run_dir, state, rec, "amended")
    return state, True


def resume(run_dir, *, root, execute=False, runtime_impl=None, runner_factory=None,
           selector=None, recording=True, now=None):
    """Re-validate the run and move it on as far as it may go.

    Blocking questions open: stay in `waiting_for_input`. No current plan:
    plan at the current requirement revision. With `execute`, a planned run
    is executed and a running one is resumed in the orchestrator.
    """
    now = now or utc_now()
    state = load(run_dir)
    rec = _Recording(run_dir, state, recording)
    if state["state"] in (COMPLETED, FAILED):
        raise VibeError("the run is %s; amend the requirements to plan again" % state["state"])
    ledger = state["clarification"]
    if clarification.waiting_for_input(ledger):
        state["state"], state["stopReason"] = WAITING_FOR_INPUT, _waiting_reason(ledger)
        _commit(run_dir, state, rec, "waiting_for_input")
        return state
    if state["state"] == RUNNING and state.get("execution") and plan_is_current(state):
        return _continue(run_dir, state, rec, root=root, runtime_impl=runtime_impl,
                         runner_factory=runner_factory, execute=execute)
    if not plan_is_current(state):
        if state.get("plan"):
            entry = _stale_plan(run_dir, state, "the plan was bound to an older requirement "
                                "revision", now)
            rec.event("plan_invalidated", status="invalidated",
                      key="plan-invalidated:%d" % entry["planRevision"], payload=entry)
        _plan(run_dir, state, rec, selector or CapabilitySelector(), now,
              label="replanned" if state.get("planHistory") else "planned")
    if execute and state["state"] == PLANNED:
        return _execute(run_dir, state, rec, root=root, runtime_impl=runtime_impl,
                        runner_factory=runner_factory)
    return state


# Execution

def _execution_problems(state, root):
    found = []
    if state["rootDigest"] != orchestrator.root_digest(root):
        found.append("the run belongs to another project root")
    if clarification.waiting_for_input(state["clarification"]):
        found.append("blocking clarification questions are open")
    if not plan_is_current(state):
        found.append("the plan is stale; run aat vibe resume to plan again")
    else:
        found += traceability_problems(state["traceability"], state["plan"])
    return found


def _runner(run_dir, runtime_impl, runner_factory, root, binder=None):
    store = checkpoint.RunStore(Path(run_dir) / ORCHESTRATOR_DIR)
    if runner_factory is not None:
        return store, runner_factory(store)
    if runtime_impl is None:
        raise VibeUnavailable("no execution runtime was given")
    redactor = runtime.Redactor([(str(Path(root).resolve()), "<project>")])
    return store, orchestrator.Orchestrator(store, runtime_impl,
                                            inspector=inspect_project.inspect,
                                            redactor=redactor,
                                            binder=binder or capability_binder(root))


def _execute(run_dir, state, rec, *, root, runtime_impl, runner_factory):
    problems = _execution_problems(state, root)
    if problems:
        raise VibeError(["execution refused: %s" % p for p in problems])
    binder = capability_binder(root)
    plan, problems = orchestrator.load_plan(orchestrator_plan(state, binder))
    if problems:
        raise VibeError(["execution refused: orchestrator plan: %s" % p for p in problems])
    store, runner = _runner(run_dir, runtime_impl, runner_factory, root, binder)
    config = {"scope": orchestration_scope(state),
              "respondents": [{"id": k, "role": v["role"], "categories": v["categories"]}
                              for k, v in sorted(state["clarification"]["respondents"].items())]}
    revision = state["plan"]["planRevision"]
    run_id = orchestrator_run_id(state)
    try:
        if store.exists(run_id):
            # A process stopped after the orchestrated run of this plan was
            # created and before its state was folded in: continue that run,
            # so accepted work is kept and never done twice.
            current = store.load(run_id)
            rec.event("orchestration_progress", status="resumed",
                      key="orchestration:interrupted:%s:%d" % (run_id, current.get("seq", 0)),
                      payload={"planRevision": revision, "orchestratorRunId": run_id,
                               "orchestratorState": current["state"],
                               "reason": "an interrupted orchestrated run of this plan is "
                                         "continued"})
            outcome = current if current["state"] not in orchestrator.RESUMABLE else \
                runner.resume(str(root), run_id, {})
            return _absorb(run_dir, state, rec, outcome)
        rec.event("orchestration_progress", status="started",
                  key="orchestration:start:%d" % revision,
                  payload={"planRevision": revision, "preset": state["preset"],
                           "tasks": len(plan["tasks"]), "workflow": plan["workflow"],
                           "orchestratorRunId": run_id})
        outcome = runner.start(str(root), plan, state["preset"], {}, clarification=config,
                               run_id=run_id)
    except checkpoint.CheckpointError as exc:
        raise VibeError("the orchestrated run cannot be loaded: %s" % exc) from None
    except orchestrator.OrchestratorError as exc:
        rec.event("issue_raised", status="refused", payload={
            "category": "orchestration", "reason": str(exc)[:500]})
        rec.summary()
        raise VibeError("execution refused: %s" % exc) from None
    return _absorb(run_dir, state, rec, outcome)


def orchestrator_run_id(state):
    """The orchestrated run id of the current plan: the same for every attempt to execute it."""
    seed = "%s\0plan-revision-%d" % (state["runId"], state["plan"]["planRevision"])
    return "ORC-" + _sha(seed.encode("utf-8"))[:12]


def _continue(run_dir, state, rec, *, root, runtime_impl, runner_factory, execute):
    execution = state["execution"]
    store, runner = _runner(run_dir, runtime_impl, runner_factory, root) if (
        execute or runner_factory) else (checkpoint.RunStore(Path(run_dir) / ORCHESTRATOR_DIR),
                                        None)
    run_id = execution["orchestratorRunId"]
    try:
        current = store.load(run_id)
    except checkpoint.CheckpointError as exc:
        raise VibeError("the orchestrated run cannot be loaded: %s" % exc) from None
    if execute and runner is not None and current["state"] in orchestrator.RESUMABLE:
        if state["rootDigest"] != orchestrator.root_digest(root):
            raise VibeError("the run belongs to another project root")
        try:
            current = runner.resume(str(root), run_id, {})
        except orchestrator.OrchestratorError as exc:
            raise VibeError("resume refused: %s" % exc) from None
    return _absorb(run_dir, state, rec, current)


def _absorb(run_dir, state, rec, outcome):
    """Fold the orchestrated run's state into the Vibe Mode run and record its progress."""
    ostate = outcome["state"]
    tasks = {k: v["status"] for k, v in sorted(outcome.get("tasks", {}).items())}
    final = outcome.get("final") or {}
    state["execution"] = {
        "orchestratorRunId": outcome["runId"], "orchestratorState": ostate,
        "stopReason": outcome.get("stopReason", ""), "tasks": tasks,
        "planRevision": state["plan"]["planRevision"], "superseded": False,
        "patchSha256": final.get("patchSha256") or None,
        "store": ORCHESTRATOR_DIR}
    if ostate == orchestrator.COMPLETED:
        state["state"], state["stopReason"] = COMPLETED, ""
    elif ostate in (orchestrator.FAILED, orchestrator.CANCELLED):
        state["state"] = FAILED
        state["stopReason"] = "the orchestrated run is %s: %s" % (ostate, outcome.get(
            "stopReason", ""))
    elif ostate == orchestrator.REPLAN_REQUIRED:
        state["state"], state["stopReason"] = REPLAN_REQUIRED, outcome.get("stopReason", "")
    elif ostate == orchestrator.WAITING_FOR_INPUT:
        state["state"] = FAILED
        state["stopReason"] = ("the orchestrated run raised business questions the Vibe Mode "
                               "ledger does not hold; amend the brief to state the rules")
    else:
        state["state"] = RUNNING
        reason = outcome.get("stopReason", "")
        if ostate == orchestrator.WAITING_APPROVAL:
            reason = ("the verified patch waits for a person's approval: aat "
                      "orchestrate-approve --root <project> --store <run-dir>/%s --digest %s %s; "
                      "then aat vibe resume" % (ORCHESTRATOR_DIR, final.get("patchSha256", "SHA"),
                                                 outcome["runId"]))
        state["stopReason"] = "the orchestrated run is %s%s" % (
            ostate, (": " + reason) if reason else "")
    rec.event("orchestration_progress", status=ostate if contracts.OUTCOME.match(ostate) else None,
              key="orchestration:%s:%s:%d" % (outcome["runId"], ostate, outcome.get("seq", 0)),
              payload={"orchestratorRunId": outcome["runId"], "orchestratorState": ostate,
                       "epics": epic_progress(state), "stopReason": outcome.get(
                           "stopReason", "")[:500]})
    if state["state"] in (COMPLETED, FAILED):
        rec.event("run_finished", status=state["state"],
                  key="finished:%s:%d" % (state["state"], state["seq"] + 1),
                  payload={"stopReason": state["stopReason"],
                           "orchestratorRunId": outcome["runId"]})
    _commit(run_dir, state, rec, state["state"])
    return state


def epic_progress(state):
    """Per epic in plan order: stories, tasks and how many tasks the orchestrated run accepted."""
    plan = state.get("plan")
    if not plan:
        return []
    execution = state.get("execution") or {}
    statuses = {} if execution.get("superseded") else execution.get("tasks") or {}
    out = []
    for epic in plan["epics"]:
        ids = [t["id"] for t in plan["tasks"] if t["epicId"] == epic["id"]]
        accepted = sum(1 for t in ids if statuses.get(t) == orchestrator.T_ACCEPTED)
        failed = sum(1 for t in ids if statuses.get(t) in (orchestrator.T_FAILED,
                                                           orchestrator.T_CANCELLED))
        out.append({"id": epic["id"], "title": epic["title"], "dependsOn": epic["dependsOn"],
                    "stories": len(epic["storyIds"]), "tasks": len(ids),
                    "accepted": accepted, "failed": failed,
                    "status": "done" if ids and accepted == len(ids) else (
                        "failed" if failed else ("in_progress" if accepted else "pending"))})
    return out


# Status and export

def status(run_dir):
    """The structured status of a run. Reads only; writes nothing."""
    state = load(run_dir)
    trace = state.get("traceability")
    recording = {"events": None, "problems": []}
    directory = Path(run_dir) / recorder.DIRECTORY
    if (directory / recorder.EVENTS).is_file():
        try:
            data = recorder.load_recording(directory)
            recording["events"] = len(data["events"])
        except (OSError, recorder.RecorderError):
            recording["problems"].append("the recording cannot be read")
    return document(state, recording=recording, trace=trace)


def document(state, recording=None, trace=None):
    """The status document of a state (also used for start, resume and preview)."""
    ledger = state["clarification"]
    pending = pending_questions(ledger)
    plan = state.get("plan")
    out = {
        "runId": state["runId"], "state": state["state"], "stopReason": state["stopReason"],
        "projectMode": state["projectMode"], "preset": state["preset"],
        "requirementRevision": ledger["requirementRevision"],
        "requirementDigest": ledger["requirementDigest"],
        "requirements": [{"id": r["id"], "text": r["text"], "mvp": r["mvp"],
                          "acceptanceCriteria": [c["id"] for c in r["acceptanceCriteria"]]}
                         for r in state["requirements"]["requirements"]],
        "mvp": state["requirements"]["mvp"],
        "pendingQuestions": pending,
        "pendingBlocking": sum(1 for q in pending if q["blocking"]),
        "answered": clarification.summary(ledger)["answeredBy"],
        "plan": None, "epics": [], "traceability": None,
        "planHistory": list(state.get("planHistory") or []),
        "execution": state.get("execution"),
        "profile": state["profile"], "recordingProblems": list(state.get("recordingProblems")
                                                              or []),
        "capabilityNotes": list(state.get("capabilityNotes") or []),
    }
    if plan:
        out["plan"] = {"planRevision": plan["planRevision"], "current": plan_is_current(state),
                       "epicOrder": plan["epicOrder"], "stories": len(plan["stories"]),
                       "tasks": [{"id": t["id"], "epicId": t["epicId"], "storyId": t["storyId"],
                                  "kind": t["kind"], "title": t["title"],
                                  "dependencies": t["dependencies"],
                                  "capabilities": [c["name"] for c in t["capabilities"]]}
                                 for t in plan["tasks"]]}
        out["epics"] = epic_progress(state)
    trace = trace or state.get("traceability")
    if trace:
        out["traceability"] = {"coverage": trace["coverage"], "problems": trace["problems"]}
    if recording is not None:
        out["recording"] = recording
    return out


def render_text(doc, action):
    """Plain text lines of a status document."""
    lines = ["Vibe Mode %s: run %s is %s" % (action, doc["runId"], doc["state"])]
    if doc.get("runDir"):
        lines.append("run directory: %s" % doc["runDir"])
    lines.append("project mode %s, preset %s, requirement revision %d"
                 % (doc["projectMode"], doc["preset"], doc["requirementRevision"]))
    if doc["stopReason"]:
        lines.append("reason: %s" % doc["stopReason"])
    lines.append("requirements (%d in scope):" % len(doc["mvp"]["inScope"]))
    for req in doc["requirements"]:
        lines.append("  %s [%s] %s" % (req["id"], req["mvp"], req["text"][:100]))
    if doc["mvp"]["outOfScope"]:
        lines.append("out of scope: %s" % "; ".join(str(x) for x in doc["mvp"]["outOfScope"]))
    if doc["pendingQuestions"]:
        lines.append("pending questions (%d blocking):" % doc["pendingBlocking"])
        for q in doc["pendingQuestions"]:
            lines.append("  %s %s [%s] %s" % (q["question_id"],
                                              "blocking" if q["blocking"] else "non-blocking",
                                              q["category"], q["question_text"]))
            for option in q["options"]:
                label = option if isinstance(option, str) else "%s: %s" % (
                    option["option_id"], option["label"])
                lines.append("      option %s" % label)
    if doc["plan"]:
        plan = doc["plan"]
        lines.append("plan revision %d (%s), epic order: %s" % (
            plan["planRevision"], "current" if plan["current"] else "stale",
            " -> ".join(plan["epicOrder"])))
        for epic in doc["epics"]:
            lines.append("  %s %s: %d stories, %d/%d tasks accepted, %s%s" % (
                epic["id"], epic["title"], epic["stories"], epic["accepted"], epic["tasks"],
                epic["status"], (" (after %s)" % ", ".join(epic["dependsOn"]))
                if epic["dependsOn"] else ""))
    if doc["traceability"]:
        coverage = doc["traceability"]["coverage"]
        lines.append("traceability: %d of %d in-scope requirements covered by checks"
                     % (coverage["covered"], coverage["requirements"]))
        for problem in doc["traceability"]["problems"]:
            lines.append("  problem: %s" % problem)
    execution = doc.get("execution")
    if execution:
        lines.append("orchestrated run %s: %s%s" % (
            execution["orchestratorRunId"], execution["orchestratorState"],
            " (superseded)" if execution.get("superseded") else ""))
    if doc.get("recording") and doc["recording"].get("events") is not None:
        lines.append("recording: %d events" % doc["recording"]["events"])
    return lines


def export(run_dir, out_dir, *, usernames=(), private_values=(), custom_patterns=(), env=None,
           recording=True):
    """Write the public-safe export bundle of a run's recording and return its manifest.

    The bundle goes to a new or empty local directory outside the run
    directory. A remote or URI destination, or one inside the run directory,
    is refused before anything is written, and the refusal is recorded.
    """
    state = load(run_dir)
    directory = Path(run_dir) / recorder.DIRECTORY
    if not (directory / recorder.EVENTS).is_file():
        raise VibeError("the run has no recording")
    rec = _Recording(run_dir, state, recording)
    rec.summary()
    values = list(private_values) + [str(Path(run_dir).resolve())]
    try:
        manifest = exporter.export_run(directory, out_dir, usernames=usernames,
                                       private_values=values, custom_patterns=custom_patterns,
                                       env=env, private_roots=[run_dir])
    except exporter.ExportRedactionError:
        rec.event("export_written", status="failed", payload={"reason": "redaction scan failed"})
        rec.summary()
        raise
    except exporter.ExportError as exc:
        # The message of an ExportError names no private value. A damaged
        # recording must not mask the refusal, so a recorder failure here is
        # dropped and the original ExportError propagates.
        try:
            rec.event("export_written", status="refused", payload={"reason": str(exc)[:500]})
            rec.summary()
        except recorder.RecorderError:
            pass
        raise
    rec.event("export_written", status="exported", payload={
        "files": len(manifest["files"]), "verification": manifest.get("verification"),
        "manifestFiles": sorted(f["name"] for f in manifest["files"])})
    rec.summary()
    return manifest
