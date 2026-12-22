"""Business clarification protocol: ask the owner before guessing, and bind work to answers.

A scope (requirements, epics, stories, acceptance criteria, out-of-scope
exclusions and decisions already made) is read as data. `detect_questions`
finds the business decisions it leaves open: a capability that is mentioned
without the rule that governs it (accounts without roles, offline use without
a conflict policy, purchases without refund rules), rules that contradict each
other, missing MVP boundaries and missing or untestable acceptance criteria.
No vague word is needed for a question to be raised, and a scope that states
every rule it implies yields no question. An optional analyzer callback may add
structured findings; they are normalized, merged with related questions and
dropped when an authoritative decision or answer already covers them.

The questions live in a ledger, a plain dictionary kept in the run state. The
ledger carries the current requirement revision and digest. Questions, answers,
task packets and verification evidence are bound to that revision and digest,
and anything bound to an older one is stale and satisfies no gate.

Only an authorized person answers. The ledger names an allowlist of
respondents, each `owner:<id>` with the role `owner` or `<kind>:<id>` with the
role `delegated_architect`. An answer records who gave it and in which role,
so a delegated answer is never presented as the owner's. Identities that name
the toolkit or an automated actor are refused, so no worker, runtime or
orchestrator can answer its own question.

Every change is appended to the ledger history; nothing is overwritten. When an
answer or a requirement changes, the revision moves on and an invalidation set
names the tasks and criteria whose plans, packets, approvals and evidence must
be produced again. Engineering defaults are recorded apart from business
answers and never change the requirement digest.

Nothing here reads or writes a file. Only the standard library and workflow
modules are used. Functions return new dictionaries and never change their
arguments.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re

import contracts
import evidencecheck
import refine

SCHEMA_VERSION = 1
CATEGORIES = contracts.CLARIFICATION_CATEGORIES
SOURCES = contracts.AMBIGUITY_SOURCES
OPEN, ANSWERED, INVALIDATED, SUPERSEDED = contracts.QUESTION_STATUSES
OWNER, DELEGATED_ARCHITECT = contracts.RESPONDENT_ROLES
WILDCARD = "*"
# Identity kinds and names that stand for the toolkit or an automated actor.
RESERVED_NAMES = frozenset({
    "toolkit", "worker", "agent", "orchestrator", "system", "auto", "automation",
    "automated", "runtime", "scheduler", "verifier", "specialist", "implementer",
    "pipeline", "aat", "ci", "service", "default", "bot", "self", "tool", "vibe"})
# Full names of the toolkit itself. A name equal to one of these, or starting
# with one, is the toolkit whatever its later parts.
RESERVED_IDENTITIES = ("android-agent-toolkit", "agent-toolkit-for-android")
# The same names, and the short form "agenttoolkit", with separators removed:
# a name that contains one once ".", "_" and "-" are dropped
# ("architect:AndroidAgentToolkit", "architect:agenttoolkit") is the toolkit.
COMPACT_IDENTITIES = ("androidagenttoolkit", "agenttoolkitforandroid", "agenttoolkit")
# Reserved words that may describe an outside person or team when they are not
# the first part of a name ("architect:android-toolkit"). Every other reserved
# word names an automated actor wherever it appears.
DESCRIPTIVE_NAMES = frozenset({"toolkit", "tool"})
# Reserved words that were added after the first release. As the first of
# several parts of a name they start an ordinary outside name
# ("owner:self-employed", "architect:vibe-studio", "architect:tool-team") and
# are accepted; as a kind, the whole name or a later part they are refused.
LEADING_NAMES = frozenset({"self", "tool", "vibe"})
SCOPE_KEYS = {"requirements", "epics", "acceptance_criteria", "out_of_scope", "decisions"}
UNIT_KEYS = {"id", "title", "text", "acceptance_criteria", "tasks", "requirement_ids",
             "stories"}
FINDING_KEYS = {"category", "source_of_ambiguity", "question_text", "reason", "impact",
                "requirement_ids", "options", "allow_custom_answer", "recommended_option",
                "blocking", "affected_tasks", "affected_verification_criteria",
                "authorized_respondent"}
ANSWER_KEYS = {"question_id", "answer", "answered_by", "respondent_role",
               "requirement_revision", "requirement_digest"}
DECISION_KEYS = {"decision_id", "topic", "default_choice", "rationale",
                 "alters_product_behavior", "category"}
MAX_SNIPPET = 120


class ClarificationError(ValueError):
    """A request refused. `problems` lists every reason."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class ClarificationBlocked(ClarificationError):
    """A task depends on a blocking question that is not answered yet."""


def _sha(data):
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _words(pattern):
    return re.compile(pattern, re.IGNORECASE)


# Rules: a capability (trigger) implies a business decision (coverage). When
# the scope mentions the capability and no text or decision states the rule,
# the decision is missing. `per_unit` rules need the rule in the same unit.
RULES = (
    {"category": "user_roles_and_permissions", "source": "missing_requirement",
     "trigger": _words(r"\b(?:admin(?:istrator)?s?|multi[- ]?users?|members|staff|"
                       r"moderators?|managers?|roles?|(?:team|household|family|group) members?|"
                       r"shared (?:accounts?|workspaces?|lists?|boards?|calendars?))\b|"
                       r"\bshar(?:e|es|ed|ing) (?:an? |the |their )?(?:\w+ )?(?:lists?|"
                       r"workspaces?|accounts?|boards?|calendars?)\b"),
     "coverage": _words(r"\bpermissions?\b|\bpermitted\b|\ballowed to\b|"
                        r"\b(?:can(?:not)?|may(?: not)?|must not) (?:view|see|read|edit|change|"
                        r"delete|remove|create|add|manage|invite|approve)\b|"
                        r"\bonly (?:the )?(?:owners?|admin(?:istrator)?s?|managers?|members?)\b|"
                        r"\brole[- ]based\b|\bread[- ]only access\b"),
     "question": "Which user roles exist, and what may each role view, create, change "
                 "and delete?",
     "impact": "Access rules decide screens, data visibility and server checks; a wrong "
               "guess exposes or hides data from the wrong people.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "authentication_and_authorization", "source": "missing_requirement",
     "trigger": _words(r"\b(?:accounts?|log ?ins?|log(?:s|ged)? in|sign(?:s|ed)?[- ]?(?:in|up)|"
                       r"registration|register|user profiles?|profiles?|passwords?)\b"),
     "coverage": _words(r"\bauthenticat\w*|\bpasskeys?\b|\bcredential manager\b|"
                        r"\b(?:sign(?:s|ed)?[- ]?in|log(?:s|ged)?[- ]?in) (?:with|using|via|through)\b|"
                        r"\bsessions? (?:expires?|expiry|timeouts?|times? out|lasts?|ends?)\b|"
                        r"\bwithout (?:an? )?(?:account|login|sign[- ]?in|signing in)\b|"
                        r"\banonymous (?:use|usage|access|users?)\b|\bguest (?:mode|access)\b|"
                        r"\blog(?:s|ged)? out (?:after|when)\b"),
     "question": "How do people sign in, how long does a session last, and what may a "
                 "signed-out person do?",
     "impact": "Sign-in method and session rules decide the first screens, token storage "
               "and what happens when a session ends.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "offline_and_sync", "source": "missing_requirement",
     "trigger": _words(r"\boffline\b|\blocal(?:ly)? cach\w*|\bcached locally\b|"
                       r"\bsync(?:s|ed|ing|hroni[sz]\w*)?\b|"
                       r"\bwithout (?:a |an )?(?:connection|network|internet)\b|"
                       r"\b(?:across|multiple|several) devices\b"),
     "ignore": "single_device",
     "coverage": _words(r"\bconflicts?\b|\blast[- ]write[- ]wins\b|\b(?:server|client|device)"
                        r"[- ]wins\b|\bmerge (?:strateg\w*|rules?)\b|\bqueued (?:until|while)\b|"
                        r"\boffline (?:writes?|edits?|changes?) (?:are|is) (?:queued|rejected|"
                        r"blocked|discarded|kept)\b|\bread[- ]only (?:while|when) offline\b"),
     "question": "What may people change while offline, and when two changes to the same "
                 "item meet, which one wins?",
     "impact": "The conflict rule decides the local schema, the sync protocol and whether "
               "people lose edits.",
     "options": [{"option_id": "queue-last-write-wins",
                  "label": "Offline changes are queued; the most recent change wins"},
                 {"option_id": "queue-server-wins",
                  "label": "Offline changes are queued; the server copy wins on conflict"},
                 {"option_id": "read-only-offline",
                  "label": "Offline use is read-only; changes need a connection"}],
     "recommended": None, "blocking": True},
    {"category": "notifications_and_background", "source": "missing_requirement",
     "trigger": _words(r"\bremind(?:ers?|s|ed)?\b|\balarms?\b|\btimers?\b|\bnotif(?:y|ies|ied|"
                       r"ications?)\b|\bpush messages?\b|\bbackground (?:jobs?|work|tasks?|"
                       r"sync|uploads?|refresh)\b|\bscheduled (?:jobs?|tasks?|reports?)\b|"
                       r"\bperiodic(?:ally)?\b"),
     "coverage": _words(r"\bnotification channels?\b|\b(?:exact|inexact) alarms?\b|"
                        r"\bdo not disturb\b|\bquiet hours\b|\bnotification permission\b|"
                        r"\bdenies (?:the )?notifications?\b|\bmissed (?:reminders?|alarms?|"
                        r"notifications?)\b|\bafter (?:a |the )?(?:device )?(?:reboot|restart)\b|"
                        r"\b(?:delivered|fires?|runs?) (?:even )?(?:when|while|if) (?:the )?"
                        r"(?:app|device|phone)\b|\bbattery (?:saver|optimi[sz]ation)\b|\bdoze\b"),
     "ignore": "in_app_timer",
     "question": "When must reminders, notifications or background work run, and what "
                 "happens if they are delayed, missed or the permission is denied?",
     "impact": "Timing guarantees decide between exact alarms, scheduled work and a "
               "foreground service, and the permission flow.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "payments_and_financial", "source": "missing_requirement",
     "trigger": _words(r"\bpurchas\w*|\bsubscri\w*|\bbilling\b|\brefunds?\b|\bpric(?:e|es|ing)\b|"
                       r"\bpayments?\b|\bpays?\b|\bcheckout\b|\bin-app products?\b|"
                       r"\bpremium (?:tier|plan|features?)\b|\bfree trials?\b"),
     "coverage": _words(r"\brefund (?:policy|within|after|is|are)\b|\bnon[- ]refundable\b|"
                        r"\b(?:failed|declined) payments?\b|\bpayment (?:fails|failure|is declined)\b|"
                        r"\bgrace period\b|\bcancel\w* (?:the |a |their )?subscriptions?\b|"
                        r"\bprorat\w+|\bbilling retr(?:y|ies)\b|\bpending purchases?\b|"
                        r"\bchargebacks?\b"),
     "question": "What happens when a payment fails or is pending, and what are the refund "
                 "and cancellation rules?",
     "impact": "Money rules decide entitlement checks, grace periods and support flows; "
               "they cannot be guessed.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "data_ownership_and_retention", "source": "missing_requirement",
     "trigger": _words(r"\buser data\b|\bpersonal (?:data|information)\b|\bexport(?:s|ed|ing)?\b|"
                       r"\bshar(?:e|es|ed|ing)\b|\bupload(?:s|ed|ing)?\b|\bback ?ups?\b|"
                       r"\bcloud storage\b"),
     "coverage": _words(r"\bretain(?:s|ed)?\b|\bretention\b|\b(?:kept|stored) for\b|"
                        r"\bdeleted (?:after|when|within|on)\b|\bdeletion\b|\berase\w*|"
                        r"\bowned by\b|\bownership\b|\bbelongs? to\b|"
                        r"\b(?:stays|remains|kept) on (?:the )?device\b"),
     "ignore": "local_sharing",
     "question": "Who owns shared or exported data, how long is it kept, and what is "
                 "deleted when a person removes it or their account?",
     "impact": "Ownership and retention decide storage, deletion jobs and what other "
               "people keep after sharing.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "privacy_and_consent", "source": "missing_requirement",
     "trigger": _words(r"\banalytics\b|\btracking\b|\btrack(?:s|ed)? (?:usage|users?|events?|"
                       r"location)\b|\blocation\b|\bcontacts\b|\bcamera\b|\bmicrophone\b|"
                       r"\bcrash reports?\b|\btelemetry\b|\badvertis\w*|\bthird[- ]part(?:y|ies)\b|"
                       r"\bhealth data\b"),
     "coverage": _words(r"\bconsent\w*|\bopt[- ]?(?:in|out)\b|\bprivacy (?:policy|notice|"
                        r"settings?)\b|\bdata safety\b|\banonymi[sz]\w*|\bpseudonym\w*|"
                        r"\bnever (?:sent|shared|leaves|uploaded)\b|\bnot collected\b|"
                        r"\bwithout (?:collecting|sending)\b"),
     "question": "What personal data is collected, with what consent, and what happens "
                 "when a person declines?",
     "impact": "Consent rules decide what may be collected at all, the first-run flow and "
               "the store's data safety declaration.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "validation_and_duplicate_actions", "source": "missing_requirement",
     "trigger": _words(r"\bsubmit\w*|\bforms?\b|\bbookings?\b|\bbook(?:s|ed)? (?:an?|the)\b|"
                       r"\borders?\b|"
                       r"\bplac(?:e|es|ed|ing) (?:an? )?orders?\b|\btransactions?\b|"
                       r"\btransfers?\b|\bsign(?:s)?[- ]?up\b|\bregistration\b|"
                       r"\b(?:creates?|adds?|enters?) (?:a |an |new )?(?:\w+ )?(?:entr(?:y|ies)|"
                       r"items?|records?|posts?|requests?|tasks?|notes?)\b"),
     "ignore": "sequence_order",
     "coverage": _words(r"\bvalidat\w*|\brequired fields?\b|\bmust (?:be|contain|have|not "
                        r"exceed|not be empty)\b|\bat (?:least|most) \d+|\b(?:maximum|minimum) "
                        r"(?:of )?\d+|\bduplicates?\b|\bidempoten\w*|\b(?:double|repeated)[- ]"
                        r"(?:taps?|clicks?|submit\w*)|\balready exists?\b|\bunique\b|"
                        r"\brejected (?:if|when)\b|\bbetween \d+ and \d+"),
     "question": "Which inputs are valid, and what happens when the same action is "
                 "submitted twice?",
     "impact": "Validation and duplicate rules decide error messages, server checks and "
               "whether people are charged or booked twice.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "state_transitions_and_failure_states", "source": "missing_requirement",
     "trigger": _words(r"\borders?\b|\bbookings?\b|\bcheckout\b|\bworkflows?\b|\blifecycle\b|"
                       r"\bstatus(?:es)?\b|\bin progress\b|\bpending\b|\bdrafts?\b|"
                       r"\bupload(?:s|ed|ing)?\b|\bdownload(?:s|ed|ing)?\b|\bpayments?\b|"
                       r"\btransfers?\b"),
     "ignore": "sequence_order",
     "coverage": _words(r"\bcancel\w*|\bfail(?:s|ed|ures?)?\b|\bretr(?:y|ies|ied)\b|"
                        r"\btime(?:s|d)? out\b|\btimeouts?\b|\bexpire[sd]?\b|\brecover\w*|"
                        r"\broll(?:s|ed)? back\b|\binterrupted\b|\babandon\w*|\berror states?\b"),
     "question": "What are the states of this flow, and what happens when it fails, is "
                 "cancelled or is interrupted?",
     "impact": "Failure and cancellation states decide the screens, retries and what is "
               "stored when a step does not finish.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "business_rules_and_invariants", "source": "underspecified_invariant",
     "per_unit": True,
     "trigger": _words(r"\blimits?\b|\bquotas?\b|\bbalances?\b|\bcredits?\b|\bpoints\b|"
                       r"\bstock\b|\binventory\b|\bcapacity\b|\bdiscounts?\b|\bstreaks?\b|"
                       r"\brewards?\b|\bdeadlines?\b"),
     "coverage": _words(r"\d|\b(?:never|always|cannot|must not|at most|at least|no more than|"
                        r"no fewer than|may not exceed)\b"),
     "question": "What exact values and rules govern these quantities, and can they ever "
                 "be exceeded or go below zero?",
     "impact": "Invariants decide data types, checks and tests; an unstated limit is a "
               "guess at a business rule.",
     "options": [], "recommended": None, "blocking": True},
    {"category": "accessibility_and_ui", "source": "missing_requirement",
     "trigger": _words(r"\bscreens?\b|\bbuttons?\b|\bforms?\b|\bdialogs?\b|\bcharts?\b|"
                       r"\bimages?\b|\bicons?\b|\buser interface\b"),
     "coverage": _words(r"\baccessib\w*|\btalkback\b|\bscreen readers?\b|\bcontent "
                        r"descriptions?\b|\bcontrast\b|\bfont scal\w*|\btouch targets?\b|"
                        r"\bwcag\b|\blarge text\b|\breduced motion\b"),
     "question": "Which accessibility level must the screens meet, for example screen "
                 "reader support, contrast and font scaling?",
     "impact": "The accessibility target decides layout, semantics and the checks a "
               "screen must pass.",
     "options": [{"option_id": "wcag-aa", "label": "WCAG 2.2 AA for every screen"},
                 {"option_id": "platform-baseline",
                  "label": "Platform baseline: labels, 48 dp targets, font scaling"}],
     "recommended": "wcag-aa", "blocking": False},
)
# Context that keeps a weak trigger word from raising a question. "shared"
# followed by app state, a ViewModel or preferences, or shared between screens,
# is state inside one app, not data shared with other people.
SHARED_LOCAL = _words(
    r"\s+(?:(?:[a-z]+-backed|room|local|in-memory|ui|app|screen|common|single)\s+){0,2}"
    r"(?:state|view ?models?|preferences|flows?|state ?flows?|repositor(?:y|ies)|"
    r"data ?stores?|databases?|daos?|cach(?:e|es)|element transitions?|components?|"
    r"modules?|code|layouts?|logic|navigation)\b|"
    r"\s+(?:[\w-]+\s+){0,3}?(?:between|across|among|by)\s+(?:the\s+)?(?:[\w-]+\s+){0,4}?"
    r"(?:screens?|tabs?|destinations?|fragments?|activities|composables?|view ?models?|"
    r"modules?|features?)\b")
# Sharing that reaches other people, other devices or a remote copy is always
# real sharing, wherever it appears in the sentence of the "share" word.
_OTHERS = (r"(?:people|persons?|others?|friends?|family|families|household|contacts?|users?|"
           r"members?|teams?|groups?|everyone|anyone|public|cloud|servers?|backend|social|"
           r"devices?|phones?|accounts?)")
SHARED_WITH_OTHERS = _words(
    r"\b(?:with|to|from|among|between|across)\s+(?:(?:an?|the|their|my|our|your|his|her|"
    r"its|other|every|each|all|a few|several|multiple|many)\s+)?"
    r"(?:[\w-]+(?:['\u2019]s?)?\s+)?" + _OTHERS + r"\b|"
    r"\bfor\s+(?:every|each|all|other|several|multiple|many)\s+(?:[\w-]+\s+)?"
    + _OTHERS + r"\b|\b(?:other|another) (?:apps?|devices?|phones?)\b|"
    r"\bshare ?sheet\b|\b(?:via|through|by|over|using)\s+(?:an?\s+|the\s+)?(?:[\w-]+\s+)?"
    r"(?:intents?|e-?mail|sms|links?|messag\w*|bluetooth|nearby share)\b|"
    r"\b(?:send|sends|sent|sending|upload\w*|export\w*|sync\w*|publish\w*|post(?:s|ed|ing)?)\b|"
    r"\bback(?:s|ed|ing)?[- ]?up\b|\bbackups?\b")
# A brief that keeps everything on the device rules out sharing data with others.
LOCAL_ONLY = _words(
    r"\b(?:offline[- ]only|local[- ]only|on[- ]device only)\b|"
    r"\bstays? (?:local|offline|on (?:the )?device)\b|"
    r"\b(?:only|solely|exclusively) (?:stored )?(?:locally|offline|on (?:the )?device)\b|"
    r"\bnever (?:leaves|sent|synced|uploaded)\b|"
    r"\bno cloud\b|\bno (?:server|network|backend|remote)[- ](?:sync\w*|storage|"
    r"backups?|cop(?:y|ies)|accounts?|databases?)\b")
# Words that suggest a timer runs, alerts, sounds or persists outside the
# foreground app. The rule is conservative: any of them in the timer's
# sentence or the next one keeps the background question.
TIMER_BACKGROUND = _words(
    r"\b(?:background|foreground service|notif\w*|alarms?|remind\w*|alerts?|"
    r"rings?|ringing|beep\w*|sounds?|plays?|playing|chim\w*|buzz\w*|vibrat\w*|tones?|"
    r"lock\w*|sleep\w*|asleep|clos(?:e|es|ed|ing)|quit\w*|kill\w*|exit\w*|"
    r"reboot\w*|restart\w*|surviv\w*|persist\w*|continu\w*|keeps? (?:running|counting|"
    r"ticking|going)|still (?:runs?|running|counts?|counting|ticks?|ticking)|schedul\w*|"
    r"minimi[sz]\w*|leaves? (?:the )?app|(?:outside|away from) (?:the )?app|"
    r"switch\w* (?:to )?(?:another|other) apps?|in the background|"
    r"(?:screen|phone|device) (?:is |goes |turns )?off|even (?:if|when|while|after))\b")


# "Order" as a sequence, not a purchase: focus, navigation, sort or display
# order, "in alphabetical order", "the order of the tabs". Only a sequence
# word right before "order" counts; a verb such as "change", "set" or "sort
# the" before it, or a following "by", can name a purchase order.
SEQUENCE_BEFORE = _words(
    r"(?:\b(?:focus|navigation|traversal|tab|keyboard|reading|sort|sorting|sorted|display|"
    r"alphabetical|chronological|numeric(?:al)?|ascending|descending|reverse|natural|"
    r"logical|visual|stacking|drawing|z|layout|insertion|creation|column|row|lexical)"
    r"(?:[\s-]+(?:focus|navigation|traversal|sort|display|reading|list|item|tab)){0,2}[\s-]+|"
    r"\bin\s+(?:(?:the\s+)?(?:same|correct|right|wrong|given|original|expected|"
    r"stable|deterministic|predictable|logical|sorted|reverse|random|ascending|descending|"
    r"alphabetical|chronological|numeric(?:al)?)\s+)?)\Z")
SEQUENCE_AFTER = _words(
    r"\s+(?:of\s+(?:the\s+)?(?:items?|elements?|entries|notes?|cards?|rows?|columns?|"
    r"screens?|tabs?|fields?|steps?|focus|navigation|appearance|operations?|traversal|"
    r"list|results?))\b|\s+(?:in\s+which|is\s+(?:sorted|alphabetical|chronological|"
    r"ascending|descending|preserved|kept))\b")
# A noun after "order" that names a purchase: "display order details".
PURCHASE_AFTER = _words(
    r"\s+(?:details?|history|status(?:es)?|items?|lines?|quantit(?:y|ies)|totals?|"
    r"numbers?|ids?|summar(?:y|ies)|confirmations?|forms?|receipts?|tracking)\b")
# Remote storage, a network or another device, named in a brief. Used only
# after negated phrases ("no network", "without a server") are removed.
REMOTE = _words(
    r"\bsync\w*|\bsynchroni[sz]\w*|\bservers?\b|\bbackends?\b|\bcloud\b|\bremote\b|"
    r"\bonline\b|\bnetwork\w*|\binternet\b|\bconnectivity\b|\bconnections?\b|"
    r"\bhttps?\b|\b(?:rest|web|remote|backend|server) apis?\b|\bwebsockets?\b|"
    r"\bupload\w*|\bfirebase\b|\bmulti[- ]?devices?\b|\bapis?\b|\bphones?\b|"
    r"\btablets?\b|\bmirror\w*|\breplicat\w*|\bpush(?:ed|es)? to\b|\bbluetooth\b|"
    r"\b(?:across|multiple|several|other|many|between|all (?:of )?(?:their|my|your)) devices\b|"
    r"\bwatch\w*|\bwear(?:ables?|\s+os)?\b|\bsmartwatch\w*|\bdesktops?\b|\blaptop\w*|"
    r"\bweb(?:\s*apps?|sites?)?\b|\bcompanion\b|\bnearby\b|\bnfc\b|\bwi-?fi\b|\btvs?\b|"
    r"\bbrowser\w*|\bcomputers?\b")
_REMOTE_NOUN = (r"(?:network(?:ing)?(?:\s+(?:access|calls?|requests?|permission))?|"
                r"internet(?:\s+(?:access|permission|connection))?|connectivity|"
                r"(?:network\s+|internet\s+)?connections?|sync(?:s|ed|ing|hroni[sz]\w*)?|"
                r"cloud(?:\s+(?:sync\w*|storage|backups?))?|servers?|backends?|"
                r"remote\s+(?:storage|databases?|apis?|cop(?:y|ies))|multi[- ]?devices?"
                r"(?:\s+(?:sync\w*|use|support))?)")
NEGATED_REMOTE = _words(
    r"\b(?:no|without|never|nor|not|zero)[\s-]+(?:an?\s+|any\s+|the\s+)?" + _REMOTE_NOUN +
    r"(?:(?:\s*,\s*|\s*,?\s+(?:or|and|nor)\s+)(?:no\s+|an?\s+|any\s+)?" + _REMOTE_NOUN +
    r")*\b")
# Another device or surface ruled out ("no companion app", "without Wi-Fi").
# Removed before REMOTE is searched; unlike NEGATED_REMOTE it does not by
# itself rule a network out for the whole app.
_DEVICE_NOUN = (r"(?:companion(?:\s+(?:apps?|devices?))?|(?:web|desktop|watch|wear\s+os|tv)"
                r"(?:\s+(?:apps?|versions?|clients?))|websites?|wi-?fi|nfc|bluetooth|"
                r"smartwatch(?:es)?|laptops?|computers?|browsers?|nearby\s+devices?)")
NEGATED_DEVICE = _words(
    r"\b(?:no|without|never|nor|not|zero)[\s-]+(?:an?\s+|any\s+|the\s+)?" + _DEVICE_NOUN +
    r"(?:(?:\s*,\s*|\s*,?\s+(?:or|and|nor)\s+)(?:no\s+|an?\s+|any\s+)?" + _DEVICE_NOUN +
    r")*\b")
# A statement that data stays on one device.
SINGLE_DEVICE = _words(r"\bsingle[- ]device\b|\b(?:on )?one device only\b|"
                       r"\bnever (?:leaves?|leave|left) (?:the |this |one )?(?:device|phone)\b")
# A negation limited to a moment: "no network calls while editing".
LIMITED = _words(r"\b(?:while|when|whenever|during|until|before|after|unless|if|except)\b")


def _sentence(text, match, following=0):
    """The sentence of a match, and the `following` sentences after it."""
    start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
    end = match.end()
    for _ in range(following + 1):
        ends = [i for i in (text.find(".", end), text.find("\n", end)) if i >= 0]
        end = min(ends) + 1 if ends else len(text)
    return text[start:end]


def _local_sharing(text, match, corpus):
    """A "share" word that names state inside the app, or "shared" in a local-only app.

    Sharing with other people, other devices or a remote copy anywhere in the
    sentence is always real sharing. The local-only relaxation covers only the
    adjective "shared"; a verb such as "Users share photos" leaves the device.
    """
    word = match.group(0).lower()
    if not word.startswith("shar"):
        return False
    if SHARED_WITH_OTHERS.search(_sentence(text, match)):
        return False
    if SHARED_LOCAL.match(text[match.end():]):
        return True
    return word == "shared" and bool(LOCAL_ONLY.search(corpus))


def _in_app_timer(text, match, corpus):
    """A timer when neither its sentence nor the next one suggests it runs, alerts,
    sounds or persists outside the foreground app."""
    if not match.group(0).lower().startswith("timer"):
        return False
    return not TIMER_BACKGROUND.search(_sentence(text, match, following=1))


def _sequence_order(text, match, corpus):
    """"order" used as a sequence (focus, navigation or sort order), not a purchase."""
    if match.group(0).lower() != "order":
        return False
    after = text[match.end():]
    if SEQUENCE_AFTER.match(after):
        return True
    return (bool(SEQUENCE_BEFORE.search(text[max(0, match.start() - 60):match.start()]))
            and not PURCHASE_AFTER.match(after))


def _single_device(text, match, corpus):
    """An offline word in a brief that keeps data on one device with no network.

    A sync or devices word inside a negation ("no sync", "without a network")
    is not a sync mention. Any other offline word is ignored only when the
    brief explicitly rules out a network, server, sync or INTERNET permission
    ("no network", "no server sync") or keeps data on a single device, and
    names no remote storage, network or other device once those negations are
    removed. "Stays local" alone does not rule out a later sync.
    """
    word = match.group(0).lower()
    if word.startswith("sync") or word.endswith("devices"):
        return any(n.start() <= match.start() and match.end() <= n.end()
                   for n in NEGATED_REMOTE.finditer(text))
    # "works without a network" asks for offline use and "no network calls
    # while editing" rules a network out only for a moment; neither rules
    # one out for the whole app.
    stated = SINGLE_DEVICE.search(corpus) or any(
        not n.group(0).lower().startswith("without")
        and not LIMITED.search(re.split(r"[.;\n]", corpus[n.end():], maxsplit=1)[0])
        for n in NEGATED_REMOTE.finditer(corpus))
    rest = SINGLE_DEVICE.sub(" ", NEGATED_DEVICE.sub(" ", NEGATED_REMOTE.sub(" ", corpus)))
    return bool(stated) and not REMOTE.search(rest)


IGNORE = {"local_sharing": _local_sharing, "in_app_timer": _in_app_timer,
          "sequence_order": _sequence_order, "single_device": _single_device}
MVP_COVERAGE = _words(r"\bout of scope\b|\bnot in (?:the )?(?:mvp|first release|v1|scope)\b|"
                      r"\bexcluded\b|\b(?:a )?later release\b|\bnon[- ]goals?\b|"
                      r"\bmvp (?:includes|excludes|is limited to)\b")
EDGE_COVERAGE = _words(r"\b(?:if|when|unless|without)\b[^.;]*\b(?:fail\w*|invalid|empty|error|"
                       r"denied|offline|no (?:network|connection|results?|data|items?)|"
                       r"duplicate\w*|exceed\w*|cancel\w*|timeouts?|times out|expired?|"
                       r"missing|lost)\b|\bedge cases?\b|\bempty states?\b")
# Pairs of statements that cannot both hold. `universal` must also match the
# second statement, so "sign in to pay" does not contradict "browse anonymously".
CONFLICTS = (
    {"category": "authentication_and_authorization",
     "first": _words(r"\banonymous(?:ly)?\b|\bwithout (?:an? )?"
                     r"(?:account|login|sign[- ]?in|signing in|registration|registering)\b|"
                     r"\bno (?:account|login|sign[- ]?in|registration) (?:is )?(?:required|"
                     r"needed)\b|\bguest (?:mode|access)\b"),
     "second": _words(r"\b(?:requires?|required|must (?:have|be|sign|log)|mandatory)\b[^.;]{0,40}"
                      r"\b(?:accounts?|log(?:ged)?[- ]?in|sign(?:ed)?[- ]?in|authenticat\w*)|"
                      r"\b(?:accounts?|log ?in|sign[- ]?in|authentication) (?:is |are )?"
                      r"(?:required|mandatory)\b|\bonly (?:signed[- ]in|logged[- ]in|"
                      r"authenticated|registered) users\b"),
     "universal": _words(r"\b(?:all|every|any|always|whole|entire)\b|\bto use the app\b|"
                         r"\bbefore (?:using|opening)\b"),
     "question": "One requirement allows use without an account and another requires an "
                 "account for everything. Which rule applies, and to which actions?"},
    {"category": "offline_and_sync",
     "first": _words(r"\boffline[- ]only\b|\b(?:only|solely|exclusively) (?:stored )?(?:locally|"
                     r"on (?:the )?device)\b|\bnever (?:leaves|sent to|synced|uploaded)\b|"
                     r"\bno (?:cloud|server|network|backend)\b"),
     "second": _words(r"\b(?:real[- ]time|cloud|server) sync\w*|\bsync(?:s|ed|hroni[sz]ed)? "
                      r"(?:to|with) (?:the )?(?:cloud|server|backend)\b|\b(?:mandatory|required|"
                      r"always[- ]on) (?:cloud|server|online|network)\b|\buploaded to (?:the )?"
                      r"(?:cloud|server)\b|\balways online\b|\brequires? (?:an? )?(?:internet|"
                      r"network) connection\b"),
     "universal": None,
     "question": "One requirement keeps data only on the device and another requires cloud "
                 "or server sync. Which rule applies?"},
)
QUANTITIES = (
    ("retention", re.compile(r"\b([a-z]+)\s+(?:are|is)\s+(?:kept|retained|stored|deleted)\s+"
                             r"(?:for|after)\s+(\d+)\s+(second|minute|hour|day|week|month|year)s?\b",
                             re.IGNORECASE)),
    ("retention", re.compile(r"\b(?:keep|retain|store)s?\s+([a-z]+)\s+for\s+(\d+)\s+"
                             r"(second|minute|hour|day|week|month|year)s?\b", re.IGNORECASE)),
    ("timeout", re.compile(r"\b([a-z]+)\s+(?:times?\s+out|expires?)\s+(?:after|in)\s+(\d+)\s+"
                           r"(second|minute|hour|day|week|month|year)s?\b", re.IGNORECASE)),
    ("limit", re.compile(r"\b(?:at most|no more than|maximum of|max(?:imum)?|up to|"
                         r"limit(?:ed)? (?:of|to))\s+(\d+)\s+([a-z]+)\b", re.IGNORECASE)),
)
QUANTITY_CATEGORY = {"retention": "data_ownership_and_retention",
                     "limit": "business_rules_and_invariants"}
UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800,
                "month": 2592000, "year": 31536000}
POLARITY = re.compile(r"\b([a-z]+)\s+(cannot|can't|can not|may not|must not|can|may)\s+"
                      r"([a-z]+)\s+([a-z]+)\b", re.IGNORECASE)
SUBJECT_STOP = frozenset({"it", "this", "that", "which", "who", "they", "you", "we", "he",
                          "she", "there", "what", "and", "or", "but"})


# Scope

def _texts(value, where, problems):
    if value is None:
        return []
    if not isinstance(value, list):
        problems.append("%s must be a list" % where)
        return []
    return value


def _criteria(value, owner, problems):
    out = []
    for index, item in enumerate(_texts(value, "%s acceptance_criteria" % owner, problems)):
        if isinstance(item, str) and item.strip():
            out.append({"id": "%s-AC%d" % (owner, index + 1), "text": item.strip()})
        elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            ident = item.get("id", "%s-AC%d" % (owner, index + 1))
            if not (isinstance(ident, str) and contracts.IDENT.match(ident)):
                problems.append("%s criterion %d needs a usable id" % (owner, index + 1))
                continue
            out.append({"id": ident, "text": item["text"].strip()})
        else:
            problems.append("%s criterion %d is not text" % (owner, index + 1))
    return out


def _idents(value, where, problems):
    out = []
    for item in _texts(value, where, problems):
        if isinstance(item, str) and contracts.IDENT.match(item):
            out.append(item)
        else:
            problems.append("%s holds an unusable id" % where)
    return out


def _unit(raw, kind, problems, epic_id=None):
    if not isinstance(raw, dict):
        problems.append("a %s is not an object" % kind)
        return None
    ident = raw.get("id")
    if not (isinstance(ident, str) and contracts.IDENT.match(ident)):
        problems.append("a %s needs a usable id" % kind)
        return None
    problems += ["%s %s has unknown key %s" % (kind, ident, k)
                 for k in sorted(set(raw) - UNIT_KEYS)]
    parts = [raw.get(k) for k in ("title", "text")]
    for part in parts:
        if part is not None and not isinstance(part, str):
            problems.append("%s %s title and text must be text" % (kind, ident))
    text = " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    return {"id": ident, "kind": kind, "text": text,
            "epic_id": epic_id if kind != "epic" else ident,
            "story_id": ident if kind == "story" else None,
            "criteria": _criteria(raw.get("acceptance_criteria"), ident, problems),
            "tasks": _idents(raw.get("tasks"), "%s %s tasks" % (kind, ident), problems),
            "requirement_ids": _idents(raw.get("requirement_ids"),
                                       "%s %s requirement_ids" % (kind, ident), problems)}


def normalize_scope(scope):
    """The scope as flat units, criteria, exclusions and decisions.

    Raises ClarificationError for a scope that cannot be read. A unit is a
    requirement, an epic or a story, with its text, criteria and the plan
    tasks that implement it (`tasks`, optional).
    """
    problems = []
    if not isinstance(scope, dict):
        raise ClarificationError(["scope is not an object"])
    problems += ["scope has unknown key %s" % k for k in sorted(set(scope) - SCOPE_KEYS)]
    units = []
    for raw in _texts(scope.get("requirements"), "requirements", problems):
        units.append(_unit(raw, "requirement", problems))
    for raw in _texts(scope.get("epics"), "epics", problems):
        epic = _unit(raw, "epic", problems)
        units.append(epic)
        if epic is None:
            continue
        for story in _texts(raw.get("stories"), "epic %s stories" % epic["id"], problems):
            units.append(_unit(story, "story", problems, epic_id=epic["id"]))
    units = [u for u in units if u is not None]
    ids = [u["id"] for u in units]
    if len(set(ids)) != len(ids):
        problems.append("scope repeats a requirement, epic or story id")
    if not units:
        problems.append("scope has no requirement, epic or story")
    out_of_scope = []
    for item in _texts(scope.get("out_of_scope"), "out_of_scope", problems):
        if isinstance(item, str) and item.strip():
            out_of_scope.append(item.strip())
        else:
            problems.append("out_of_scope holds an item that is not text")
    decisions = []
    for index, raw in enumerate(_texts(scope.get("decisions"), "decisions", problems)):
        if not (isinstance(raw, dict) and raw.get("category") in CATEGORIES
                and isinstance(raw.get("text"), str) and raw["text"].strip()):
            problems.append("decision %d needs a known category and text" % (index + 1))
            continue
        decisions.append({"category": raw["category"], "text": raw["text"].strip(),
                          "question_ids": _idents(raw.get("question_ids"),
                                                  "decision %d question_ids" % (index + 1),
                                                  problems)})
    if problems:
        raise ClarificationError(problems)
    return {"units": units,
            "criteria": _criteria(scope.get("acceptance_criteria"), "SCOPE", []),
            "out_of_scope": out_of_scope, "decisions": decisions}


def scope_digest(normalized):
    return _sha(normalized)


def unit_digests(normalized):
    """Digest of each unit, to find which requirements a revision changed."""
    return {u["id"]: _sha(u) for u in normalized["units"]}


# Detection

def _unit_text(unit):
    return " ".join([unit["text"]] + [c["text"] for c in unit["criteria"]])


def _all_text(normalized):
    parts = [_unit_text(u) for u in normalized["units"]]
    parts += [c["text"] for c in normalized["criteria"]] + normalized["out_of_scope"]
    return "\n".join(parts)


def _decided(normalized, category):
    return any(d["category"] == category for d in normalized["decisions"])


def _snippet(text, match):
    start = max(0, text.rfind(".", 0, match.start()) + 1)
    end = text.find(".", match.end())
    end = len(text) if end < 0 else end
    piece = " ".join(text[start:end].split())
    return piece if len(piece) <= MAX_SNIPPET else piece[:MAX_SNIPPET - 3] + "..."


def _targets(units):
    """Tasks and criteria the units cover; no task mapping on any unit means scope-wide."""
    tasks = [] if any(not u["tasks"] for u in units) else sorted(
        {t for u in units for t in u["tasks"]})
    criteria = sorted({c["id"] for u in units for c in u["criteria"]})
    return tasks, criteria


def _finding(category, source, units, question, reason, impact, options=(),
             recommended=None, blocking=True):
    tasks, criteria = _targets(units)
    return {"category": category, "source_of_ambiguity": source,
            "requirement_ids": sorted({u["id"] for u in units}),
            "question_text": question, "reason": reason, "impact": impact,
            "options": [dict(o) if isinstance(o, dict) else o for o in options],
            "allow_custom_answer": True, "recommended_option": recommended,
            "blocking": blocking, "affected_tasks": tasks,
            "affected_verification_criteria": criteria}


def _missing_rule_findings(normalized):
    found = []
    corpus = _all_text(normalized)
    for rule in RULES:
        if _decided(normalized, rule["category"]):
            continue
        hits, terms = [], set()
        for unit in normalized["units"]:
            text = _unit_text(unit)
            ignore = IGNORE.get(rule.get("ignore"))
            matched = sorted({m.group(0).lower().strip() for m in rule["trigger"].finditer(text)
                              if not (ignore and ignore(text, m, corpus))})
            if not matched:
                continue
            covered = rule["coverage"].search(text if rule.get("per_unit") else corpus)
            if not covered:
                hits.append(unit)
                terms.update(matched)
        if hits:
            names = ", ".join(u["id"] for u in hits)
            reason = ("%s mention%s %s, but no requirement or decision states the rule "
                      "that governs it." % (names, "s" if len(hits) == 1 else "",
                                            ", ".join(sorted(terms)[:6])))
            found.append(_finding(rule["category"], rule["source"], hits, rule["question"],
                                  reason, rule["impact"], rule["options"],
                                  rule["recommended"], rule["blocking"]))
    return found


def _conflict_findings(normalized):
    found = []
    units = normalized["units"]
    for rule in CONFLICTS:
        if _decided(normalized, rule["category"]):
            continue
        firsts, seconds = [], []
        for unit in units:
            text = _unit_text(unit)
            for match in rule["first"].finditer(text):
                firsts.append((unit, match, text))
            for match in rule["second"].finditer(text):
                snippet = _snippet(text, match)
                if rule["universal"] is None or rule["universal"].search(snippet):
                    seconds.append((unit, match, text))
        pairs = [(a, b) for a in firsts for b in seconds
                 if a[0]["id"] != b[0]["id"] or a[1].end() <= b[1].start()
                 or b[1].end() <= a[1].start()]
        if not pairs:
            continue
        (unit_a, match_a, text_a), (unit_b, match_b, text_b) = pairs[0]
        involved = {}
        for first, second in pairs:
            involved.setdefault(first[0]["id"], first[0])
            involved.setdefault(second[0]["id"], second[0])
        reason = "%s says \"%s\" but %s says \"%s\"." % (
            unit_a["id"], _snippet(text_a, match_a), unit_b["id"], _snippet(text_b, match_b))
        found.append(_finding(rule["category"], "conflicting_requirement",
                              list(involved.values()), rule["question"], reason,
                              "Contradictory rules cannot both be built or tested; one must "
                              "be chosen before work starts."))
    found += _quantity_conflicts(normalized)
    found += _polarity_conflicts(normalized)
    return found


def _singular(word):
    word = word.lower()
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _quantity_conflicts(normalized):
    facts = {}
    for unit in normalized["units"]:
        text = _unit_text(unit)
        for kind, pattern in QUANTITIES:
            for match in pattern.finditer(text):
                if kind == "limit":
                    value, noun = int(match.group(1)), _singular(match.group(2))
                else:
                    noun = _singular(match.group(1))
                    value = int(match.group(2)) * UNIT_SECONDS[match.group(3).lower()]
                facts.setdefault((kind, noun), []).append((value, unit, _snippet(text, match)))
    found = []
    for (kind, noun), values in sorted(facts.items(), key=lambda kv: kv[0]):
        if len({v for v, _, _ in values}) < 2:
            continue
        category = QUANTITY_CATEGORY.get(kind) or (
            "authentication_and_authorization" if noun in ("session", "token", "login")
            else "state_transitions_and_failure_states")
        if _decided(normalized, category):
            continue
        units = list({u["id"]: u for _, u, _ in values}.values())
        reason = "; ".join("%s says \"%s\"" % (u["id"], s) for _, u, s in values[:4])
        found.append(_finding(category, "conflicting_requirement", units,
                              "Requirements give different values for the %s of %s. "
                              "Which value applies?" % (kind, noun), reason + ".",
                              "A number in a rule is tested exactly; two values cannot both "
                              "pass."))
    return found


def _polarity_conflicts(normalized):
    facts = {}
    for unit in normalized["units"]:
        text = _unit_text(unit)
        for match in POLARITY.finditer(text):
            subject = match.group(1).lower()
            if subject in SUBJECT_STOP:
                continue
            negative = match.group(2).lower() in ("cannot", "can't", "can not", "may not",
                                                  "must not")
            key = (_singular(subject), match.group(3).lower(), _singular(match.group(4)))
            facts.setdefault(key, {True: [], False: []})[negative].append(
                (unit, _snippet(text, match)))
    found = []
    if _decided(normalized, "user_roles_and_permissions"):
        return found
    for key in sorted(facts):
        sides = facts[key]
        if not (sides[True] and sides[False]):
            continue
        allowed, denied = sides[False][0], sides[True][0]
        units = list({u["id"]: u for u, _ in sides[True] + sides[False]}.values())
        found.append(_finding(
            "user_roles_and_permissions", "conflicting_requirement", units,
            "May %s %s %s or not, and under which conditions?" % key,
            "%s says \"%s\" but %s says \"%s\"." % (allowed[0]["id"], allowed[1],
                                                    denied[0]["id"], denied[1]),
            "Permission rules are enforced in code and tests; the app cannot both allow "
            "and refuse the same action."))
    return found


def _structural_findings(normalized):
    found = []
    units = normalized["units"]
    corpus = _all_text(normalized)
    if (not normalized["out_of_scope"] and not MVP_COVERAGE.search(corpus)
            and not _decided(normalized, "mvp_boundaries_and_out_of_scope")):
        found.append(dict(_finding(
            "mvp_boundaries_and_out_of_scope", "scope_boundary_gap", units,
            "What is explicitly out of scope for this release?",
            "The scope lists what to build but nothing it excludes.",
            "Without exclusions every adjacent feature is a candidate; the release has no "
            "edge to verify against."), affected_tasks=[]))
    if _decided(normalized, "acceptance_criteria_and_edge_cases"):
        return found
    referenced = {r for u in units if u["kind"] == "story" and u["criteria"]
                  for r in u["requirement_ids"]}
    epics_with = {u["epic_id"] for u in units if u["kind"] == "story" and u["criteria"]}
    lacking = [u for u in units if not u["criteria"] and not (
        (u["kind"] == "requirement" and (u["id"] in referenced or normalized["criteria"]))
        or (u["kind"] == "epic" and u["id"] in epics_with))]
    if lacking:
        found.append(_finding(
            "acceptance_criteria_and_edge_cases", "missing_requirement", lacking,
            "What observable result proves each of these is done?",
            "%s %s no acceptance criteria." % (", ".join(u["id"] for u in lacking),
                                               "has" if len(lacking) == 1 else "have"),
            "Without criteria nothing can be verified, so no task can be accepted."))
    vague = [(u, c, refine.ambiguities(c["text"])) for u in units for c in u["criteria"]]
    vague = [(u, c, words) for u, c, words in vague if words]
    if vague:
        found.append(_finding(
            "acceptance_criteria_and_edge_cases", "semantic_gap",
            list({u["id"]: u for u, _, _ in vague}.values()),
            "Which concrete, testable behaviour does each of these criteria mean?",
            "; ".join("%s uses %s" % (c["id"], ", ".join(w)) for _, c, w in vague) + ".",
            "A criterion that cannot be tested cannot accept a task."))
    criteria = [c["text"] for u in units for c in u["criteria"]] + [
        c["text"] for c in normalized["criteria"]]
    if criteria and not any(EDGE_COVERAGE.search(text) for text in criteria):
        found.append(_finding(
            "acceptance_criteria_and_edge_cases", "edge_case_gap",
            [u for u in units if u["criteria"]] or units,
            "What should happen for empty, invalid, failed or cancelled cases?",
            "Every acceptance criterion describes a success path only.",
            "Unstated edge cases are decided by whoever writes the code.", blocking=False))
    return found


def builtin_findings(normalized):
    """Findings of the built-in rules, before filtering."""
    return (_conflict_findings(normalized) + _missing_rule_findings(normalized)
            + _structural_findings(normalized))


def normalize_findings(raw, normalized):
    """`(findings, rejected)` from an analyzer's output.

    A finding needs a known category and a question; unknown keys, unknown
    requirement ids and malformed values are rejected with a reason, never
    guessed.
    """
    findings, rejected = [], []
    if raw is None:
        return findings, rejected
    if not isinstance(raw, list):
        return findings, [{"index": None, "reason": "analyzer output is not a list"}]
    known = {u["id"]: u for u in normalized["units"]}
    for index, item in enumerate(raw):
        reasons = []
        if not isinstance(item, dict):
            rejected.append({"index": index, "reason": "finding is not an object"})
            continue
        reasons += ["unknown key %s" % k for k in sorted(set(item) - FINDING_KEYS)]
        if item.get("category") not in CATEGORIES:
            reasons.append("unknown category")
        source = item.get("source_of_ambiguity", "semantic_gap")
        if source not in SOURCES:
            reasons.append("unknown source_of_ambiguity")
        question = item.get("question_text")
        if not (isinstance(question, str) and question.strip()):
            reasons.append("no question_text")
        ids = item.get("requirement_ids", [])
        if not (isinstance(ids, list) and all(isinstance(i, str) and i in known for i in ids)):
            reasons.append("requirement_ids name an unknown requirement")
            ids = []
        for key in ("reason", "impact"):
            if key in item and not isinstance(item[key], str):
                reasons.append("%s is not text" % key)
        if "blocking" in item and not isinstance(item["blocking"], bool):
            reasons.append("blocking is not true or false")
        options = item.get("options", [])
        if contracts.field_problems("clarification", "options", options):
            reasons.append("options are malformed")
        custom = item.get("allow_custom_answer", True)
        if not isinstance(custom, bool):
            reasons.append("allow_custom_answer is not true or false")
        elif not custom and not options:
            reasons.append("a closed question needs options")
        for key in ("affected_tasks", "affected_verification_criteria"):
            if key in item and contracts.field_problems("clarification", key, item[key]):
                reasons.append("%s is not a list of ids" % key)
        respondent = item.get("authorized_respondent")
        if respondent is not None and respondent_problems(respondent):
            reasons.append("authorized_respondent is not usable")
        if reasons:
            rejected.append({"index": index, "reason": "; ".join(reasons)})
            continue
        units = [known[i] for i in ids]
        tasks, criteria = _targets(units) if units else ([], [])
        findings.append({
            "category": item["category"], "source_of_ambiguity": source,
            "requirement_ids": sorted(set(ids)), "question_text": question.strip(),
            "reason": item.get("reason", "") or "Raised by the semantic analyzer.",
            "impact": item.get("impact", "") or "Decides product behaviour.",
            "options": copy.deepcopy(options),
            "allow_custom_answer": custom,
            "recommended_option": item.get("recommended_option")
            if isinstance(item.get("recommended_option"), str) else None,
            "blocking": item.get("blocking", True),
            "affected_tasks": sorted(set(item.get("affected_tasks", tasks))),
            "affected_verification_criteria": sorted(set(
                item.get("affected_verification_criteria", criteria))),
            "authorized_respondent": item.get("authorized_respondent")})
    return findings, rejected


def _related(a, b):
    if (a["category"], a["source_of_ambiguity"]) != (b["category"], b["source_of_ambiguity"]):
        return False
    ids_a, ids_b = set(a["requirement_ids"]), set(b["requirement_ids"])
    return ids_a == ids_b or bool(ids_a & ids_b)


def _merge(base, extra):
    out = dict(base)
    out["requirement_ids"] = sorted(set(base["requirement_ids"]) | set(extra["requirement_ids"]))
    if " ".join(extra["question_text"].lower().split()) not in " ".join(
            base["question_text"].lower().split()):
        out["question_text"] = "%s %s" % (base["question_text"], extra["question_text"])
    if extra["reason"] and extra["reason"] not in base["reason"]:
        out["reason"] = "%s %s" % (base["reason"], extra["reason"])
    scope_wide = not base["affected_tasks"] or not extra["affected_tasks"]
    out["affected_tasks"] = [] if scope_wide else sorted(
        set(base["affected_tasks"]) | set(extra["affected_tasks"]))
    out["affected_verification_criteria"] = sorted(
        set(base["affected_verification_criteria"]) | set(extra["affected_verification_criteria"]))
    labels = {o if isinstance(o, str) else o["option_id"] for o in base["options"]}
    out["options"] = list(base["options"]) + [
        o for o in extra["options"] if (o if isinstance(o, str) else o["option_id"]) not in labels]
    out["blocking"] = base["blocking"] or extra["blocking"]
    if out.get("recommended_option") is None:
        out["recommended_option"] = extra.get("recommended_option")
    return out


def group_findings(findings):
    """Related findings (same category and source, shared requirements) as one."""
    grouped = []
    for finding in findings:
        for index, existing in enumerate(grouped):
            if _related(existing, finding):
                grouped[index] = _merge(existing, finding)
                break
        else:
            grouped.append(dict(finding))
    return grouped


def _resolved(finding, normalized, questions):
    """Whether an authoritative decision or a standing answer already covers it."""
    if _decided(normalized, finding["category"]):
        return True
    ids = set(finding["requirement_ids"])
    for question in questions:
        if question["status"] != ANSWERED or question["category"] != finding["category"]:
            continue
        if question["source_of_ambiguity"] == finding["source_of_ambiguity"] and \
                ids <= set(question["requirement_ids"]):
            return True
    return False


def question_id(finding):
    key = [finding["category"], finding["source_of_ambiguity"], finding["requirement_ids"]]
    return "CQ-" + _sha(key)[:12]


def _question(finding, run_id, binding, respondent, normalized):
    units = {u["id"]: u for u in normalized["units"]}
    related = [units[i] for i in finding["requirement_ids"] if i in units]
    epics = sorted({u["epic_id"] for u in related if u["epic_id"]})
    stories = sorted({u["story_id"] for u in related if u["story_id"]})
    return {
        "schemaVersion": contracts.SCHEMA_VERSION, "question_id": question_id(finding),
        "run_id": run_id, "requirement_ids": list(finding["requirement_ids"]),
        "epic_id": epics[0] if len(epics) == 1 else None,
        "story_id": stories[0] if len(stories) == 1 else None,
        "requirement_revision": binding[contracts.BINDING_KEYS[0]],
        "requirement_digest": binding[contracts.BINDING_KEYS[1]],
        "category": finding["category"], "source_of_ambiguity": finding["source_of_ambiguity"],
        "question_text": finding["question_text"], "reason": finding["reason"],
        "impact": finding["impact"], "options": copy.deepcopy(finding["options"]),
        "allow_custom_answer": finding["allow_custom_answer"],
        "recommended_option": finding["recommended_option"],
        "blocking": finding["blocking"], "status": OPEN,
        "authorized_respondent": finding.get("authorized_respondent") or respondent,
        "respondent_role": None, "answered_by": None, "answer": None,
        "answer_timestamp": None, "answer_revision": None,
        "affected_tasks": list(finding["affected_tasks"]),
        "affected_verification_criteria": list(finding["affected_verification_criteria"])}


def _analyze(analyzer, normalized):
    if analyzer is None:
        return [], []
    try:
        raw = analyzer(copy.deepcopy(normalized))
    except Exception as exc:  # noqa: BLE001 - any analyzer failure is reported, not hidden
        raise ClarificationError(["the semantic analyzer failed (%s)"
                                  % exc.__class__.__name__]) from None
    return normalize_findings(raw, normalized)


def detect_questions(scope, *, run_id="RUN", binding=None, respondent="owner:example",
                     analyzer=None, existing=()):
    """`(questions, rejected)`: the open business questions of a scope.

    `existing` are questions already in the ledger; a finding they answer, or
    that has the same question id, is not asked again. `binding` defaults to
    revision 1 of this scope with no answers.
    """
    normalized = normalize_scope(scope)
    binding = binding or contracts.requirement_binding(1, requirement_digest(
        scope_digest(normalized), []))
    extra, rejected = _analyze(analyzer, normalized)
    findings = group_findings(builtin_findings(normalized) + extra)
    findings = [f for f in findings if not _resolved(f, normalized, existing)]
    known = {q["question_id"] for q in existing}
    questions = []
    for finding in findings:
        question = _question(finding, run_id, binding, respondent, normalized)
        if question["question_id"] in known:
            live = [q for q in existing if q["question_id"] == question["question_id"]
                    and q["status"] in (OPEN, ANSWERED)]
            if live:
                continue
            question["question_id"] = "%s-r%d" % (question["question_id"],
                                                  binding[contracts.BINDING_KEYS[0]])
        questions.append(question)
    for question in questions:
        problems = contracts.shape_problems("clarification", question)
        if problems:
            raise ClarificationError(problems)
    return questions, rejected


# Respondents

def respondent_problems(identity):
    """Why an identity can never answer a business question. Empty means it may."""
    if not (isinstance(identity, str) and contracts.RESPONDENT.fullmatch(identity)):
        return ["respondent %r is not of the form <kind>:<id>" % (identity,)]
    # An identity is the toolkit or one of its automated actors when its kind
    # is reserved ("agent:x", "bot:x"), its name is a full name of the toolkit
    # or starts with one ("tool:android-agent-toolkit"), or any part of its
    # name, split on ".", "_" or "-", is an actor word ("auto-answer",
    # "review-agent", "release-bot"). A name that contains a full name of the
    # toolkit once separators are removed ("AndroidAgentToolkit") is refused
    # too. A descriptive word (DESCRIPTIVE_NAMES) after the first part only
    # describes an outside person or team ("architect:android-toolkit",
    # "reviewer:mobile-toolkit"), and a word of LEADING_NAMES that only starts
    # a longer name ("owner:self-employed", "architect:vibe-studio") is an
    # ordinary name; both are accepted.
    kind, _, name = identity.partition(":")
    kind = kind.lower()
    parts = [t for t in re.split(r"[._-]", name.lower()) if t]
    joined = "-".join(parts)
    reserved = []
    if kind in RESERVED_NAMES:
        reserved.append(kind)
    reserved += [full for full in RESERVED_IDENTITIES
                 if joined == full or joined.startswith(full + "-")]
    compact = "".join(parts)
    if not reserved:
        reserved += [full for full in COMPACT_IDENTITIES if full in compact][:1]
    for position, part in enumerate(parts):
        if part not in RESERVED_NAMES or part in reserved:
            continue
        if position and part in DESCRIPTIVE_NAMES:
            continue
        if not position and len(parts) > 1 and part in LEADING_NAMES:
            continue
        reserved.append(part)
    if reserved:
        return ["respondent %s names the toolkit or an automated actor (%s); only the "
                "owner or a delegated architect may answer" % (identity, ", ".join(reserved))]
    return []


def normalize_respondents(respondents):
    """The allowlist as `{identity: {"role", "categories"}}`.

    Each entry is `{"id", "role", "categories"}`; `categories` limits what a
    delegated architect may decide (absent or null means every category). An
    `owner:` identity must have the role `owner` and every other identity the
    role `delegated_architect`, so a delegate can never be recorded as the
    owner. At least one owner is required.
    """
    problems, out = [], {}
    if not isinstance(respondents, list) or not respondents:
        raise ClarificationError(["the respondent allowlist must be a non empty list"])
    for entry in respondents:
        if not isinstance(entry, dict):
            problems.append("a respondent entry is not an object")
            continue
        identity, role = entry.get("id"), entry.get("role")
        found = respondent_problems(identity)
        if not found and role not in contracts.RESPONDENT_ROLES:
            found.append("respondent %s has an unknown role" % identity)
        if not found and (identity.startswith("owner:") != (role == OWNER)):
            found.append("respondent %s cannot hold the role %s; owner identities are "
                         "owner:<id> and every other identity is a delegated architect"
                         % (identity, role))
        categories = entry.get("categories")
        if categories is not None and not (isinstance(categories, list) and all(
                c in CATEGORIES for c in categories)):
            found.append("respondent %s lists an unknown category" % identity)
        if not found and identity in out:
            found.append("respondent %s is listed twice" % identity)
        problems += found
        if not found:
            out[identity] = {"role": role,
                             "categories": sorted(categories) if categories is not None else None}
    if not any(v["role"] == OWNER for v in out.values()):
        problems.append("the respondent allowlist names no owner")
    if problems:
        raise ClarificationError(problems)
    return out


# Ledger

def requirement_digest(scope_sha, questions):
    """Digest of the requirements: the scope and every standing business answer."""
    answers = sorted([q["question_id"], q["answer"], q["answer_revision"]]
                     for q in questions if q["status"] == ANSWERED)
    return _sha({"scope": scope_sha, "answers": answers})


def binding(ledger):
    return contracts.requirement_binding(ledger["requirementRevision"],
                                         ledger["requirementDigest"])


def _event(ledger, event, at, question=None, **detail):
    entry = {"seq": len(ledger["history"]) + 1, "event": event, "at": at,
             "requirementRevision": ledger["requirementRevision"],
             "requirementDigest": ledger["requirementDigest"]}
    if question is not None:
        entry["questionId"] = question["question_id"]
        entry["snapshot"] = copy.deepcopy(question)
    entry.update(detail)
    ledger["history"].append(entry)


def _check_time(now):
    if not (isinstance(now, str) and contracts.UTC_TIMESTAMP.match(now)):
        raise ClarificationError(["the time must be an ISO-8601 UTC timestamp"])


def open_ledger(run_id, scope, respondents, *, now, policy=None, analyzer=None):
    """A new ledger at requirement revision 1 with the questions the scope raises."""
    _check_time(now)
    if not (isinstance(run_id, str) and contracts.IDENT.match(run_id)):
        raise ClarificationError(["the run id is not usable"])
    allow = normalize_respondents(respondents)
    policy = dict(policy or {})
    if set(policy) - {"allowPartialProgress"} or not isinstance(
            policy.get("allowPartialProgress", False), bool):
        raise ClarificationError(["policy holds only allowPartialProgress, true or false"])
    normalized = normalize_scope(scope)
    scope_sha = scope_digest(normalized)
    owner = sorted(i for i, v in allow.items() if v["role"] == OWNER)[0]
    first = contracts.requirement_binding(1, requirement_digest(scope_sha, []))
    questions, rejected = detect_questions(scope, run_id=run_id, binding=first,
                                           respondent=owner, analyzer=analyzer)
    _check_assignees(questions, allow)
    ledger = {"schemaVersion": SCHEMA_VERSION, "kind": "clarification-ledger",
              "runId": run_id, "requirementRevision": 1,
              "requirementDigest": first[contracts.BINDING_KEYS[1]],
              "scopeDigest": scope_sha, "unitDigests": unit_digests(normalized),
              "decisionCategories": _decision_categories(normalized),
              "unitTargets": _unit_targets(normalized),
              "respondents": allow, "defaultRespondent": owner,
              "policy": {"allowPartialProgress": bool(policy.get("allowPartialProgress"))},
              "questions": [], "engineeringDecisions": [], "history": [],
              "invalidations": [], "rejectedFindings": rejected}
    _event(ledger, "opened", now)
    for question in questions:
        ledger["questions"].append(question)
        _event(ledger, "asked", now, question)
    return ledger


def _decision_categories(normalized):
    return sorted({d["category"] for d in normalized["decisions"]})


def _unit_targets(normalized):
    return {u["id"]: {"tasks": list(u["tasks"]), "criteria": [c["id"] for c in u["criteria"]]}
            for u in normalized["units"]}


def _check_assignees(questions, allow):
    bad = sorted({q["authorized_respondent"] for q in questions
                  if q["authorized_respondent"] not in allow})
    if bad:
        raise ClarificationError(["a question is assigned to %s, who is not an authorized "
                                  "respondent" % b for b in bad])


def ledger_problems(ledger):
    """Shape and integrity problems of a ledger. Empty means it is sound.

    Every question and engineering decision must have its shape; then
    `integrity_problems` checks that the ledger was not edited by hand.
    """
    found = []
    for question in ledger.get("questions", []):
        found += ["%s: %s" % (question.get("question_id"), p)
                  for p in contracts.shape_problems("clarification", question)]
    for decision in ledger.get("engineeringDecisions", []):
        found += engineering_decision_problems(decision)
    return found or integrity_problems(ledger)


def integrity_problems(ledger):
    """Why a ledger of sound shape cannot be trusted. Empty means it can.

    Each answered question must name an allowed respondent in the role the
    allowlist gives them, the requirement digest must match the scope digest
    and the standing answers, and the history must be numbered 1, 2, 3 and so
    on without a gap or a repeat.
    """
    found = []
    allow = ledger.get("respondents")
    if not isinstance(allow, dict):
        return ["the ledger has no respondent allowlist"]
    for item in ledger["questions"]:
        if item["status"] != ANSWERED:
            continue
        ident, by, role = item["question_id"], item["answered_by"], item["respondent_role"]
        found += ["question %s: %s" % (ident, p) for p in respondent_problems(by)]
        entry = allow.get(by)
        if not isinstance(entry, dict):
            found.append("question %s was answered by %s, who is not an authorized "
                         "respondent" % (ident, by))
        elif entry.get("role") != role:
            found.append("question %s was answered by %s as %s, but the allowlist gives "
                         "the role %s" % (ident, by, role, entry.get("role")))
    try:
        digest = requirement_digest(ledger.get("scopeDigest"), ledger["questions"])
    except (KeyError, TypeError):
        digest = None
    if not isinstance(ledger.get("scopeDigest"), str) or digest != ledger.get(
            "requirementDigest"):
        found.append("the requirement digest does not match the scope and the answers")
    seqs = [e.get("seq") if isinstance(e, dict) else None for e in ledger["history"]]
    if seqs != list(range(1, len(seqs) + 1)):
        found.append("the clarification history is not numbered 1, 2, 3 in order")
    return found


def history_problems(before, after):
    """Whether `after` keeps every history entry of `before` unchanged and in order."""
    old, new = before.get("history", []), after.get("history", [])
    if new[:len(old)] != old:
        return ["the clarification history was rewritten"]
    return []


def question(ledger, ident):
    for item in ledger["questions"]:
        if item["question_id"] == ident:
            return item
    return None


def open_questions(ledger, blocking_only=False):
    return [q for q in ledger["questions"]
            if q["status"] == OPEN and (q["blocking"] or not blocking_only)]


def waiting_for_input(ledger):
    """Whether any blocking question is still open."""
    return bool(open_questions(ledger, blocking_only=True))


# The dispatch gate

def task_blockers(ledger, task_id):
    """Ids of the open blocking questions that keep `task_id` from being dispatched.

    A question with no affected tasks is scope-wide and blocks every task. A
    task outside every open blocking question may proceed only when the
    policy explicitly allows partial progress and no scope-wide question is
    open; otherwise every open blocking question blocks it.
    """
    blocking = open_questions(ledger, blocking_only=True)
    if not blocking:
        return []
    scope_wide = [q["question_id"] for q in blocking if not q["affected_tasks"]]
    direct = [q["question_id"] for q in blocking if task_id in q["affected_tasks"]]
    if scope_wide or direct:
        return sorted(set(scope_wide + direct))
    if ledger["policy"].get("allowPartialProgress") is True:
        return []
    return sorted(q["question_id"] for q in blocking)


def scope_blocked(ledger):
    """Whether no task at all may be dispatched while the questions stay open."""
    blocking = open_questions(ledger, blocking_only=True)
    return bool(blocking) and (any(not q["affected_tasks"] for q in blocking)
                               or ledger["policy"].get("allowPartialProgress") is not True)


def dispatch_problems(ledger, task_id, packet=None):
    """Why `task_id` may not be dispatched now. Empty means it may.

    With a `packet`, the packet must also be bound to the current requirement
    revision and digest.
    """
    found = ["task %s waits for the answer to clarification question %s" % (task_id, q)
             for q in task_blockers(ledger, task_id)]
    if packet is not None:
        found += ["task packet: %s" % p for p in contracts.requirement_binding_problems(
            packet, binding(ledger))]
    return found


def assert_dispatchable(ledger, task_id, packet=None):
    """Raise ClarificationBlocked when `dispatch_problems` finds a reason."""
    problems = dispatch_problems(ledger, task_id, packet)
    if problems:
        raise ClarificationBlocked(problems)


# Revision binding

def bind(record, ledger):
    """A copy of a packet or task record bound to the current requirements."""
    out = dict(record)
    out.update(binding(ledger))
    return out


def bind_evidence(evidence, ledger):
    """A sealed copy of an evidence record bound to the current requirements."""
    return evidencecheck.bind(evidence, binding(ledger))


def packet_problems(packet, ledger):
    return contracts.requirement_binding_problems(packet, binding(ledger))


def evidence_problems(evidence, ledger):
    """Why evidence is not bound to the current requirements, or has a broken seal."""
    found = list(evidencecheck.verify_signature(evidence))
    return found + evidencecheck.requirement_problems(evidence, binding(ledger))


def question_binding_problems(item, ledger):
    return contracts.requirement_binding_problems(
        item, binding(ledger), keys=("requirement_revision", "requirement_digest"))


def verification_problems(ledger, evidence, criteria=None):
    """Why a set of evidence records cannot satisfy verification now.

    Every record, or every record of `criteria` when given, must be intact and
    bound to the current requirement revision and digest. When `criteria` is
    given, each of them is mandatory: a criterion with no record is reported
    as missing, so absent evidence never passes for present evidence.
    """
    found = []
    for record in evidence:
        if criteria is not None and record.get("criterionId") not in criteria:
            continue
        found += ["%s: %s" % (record.get("criterionId", "?"), p)
                  for p in evidence_problems(record, ledger)]
    if criteria is not None:
        found += missing_evidence(evidence, criteria)
    return found


def missing_evidence(evidence, criteria):
    """One problem per mandatory criterion that no evidence record covers."""
    covered = {r.get("criterionId") for r in evidence if isinstance(r, dict)}
    return ["%s: mandatory verification evidence is missing" % c
            for c in sorted(set(criteria) - covered)]


def invalidates(invalidation, task_id=None, criterion_id=None):
    """Whether an invalidation set covers a task or a criterion."""
    tasks = invalidation.get("tasks", [])
    if task_id is not None and (WILDCARD in tasks or task_id in tasks):
        return True
    criteria = invalidation.get("criteria", [])
    return criterion_id is not None and (WILDCARD in criteria or criterion_id in criteria)


def carry_forward(record, invalidation, task_id=None, criterion_id=None):
    """`record` rebound to the new revision, or None when the change invalidates it.

    Only a record bound to the revision the change started from, for a task
    and criterion the change does not touch, is carried forward. Evidence is
    sealed again.
    """
    start = contracts.requirement_binding(invalidation["fromRevision"],
                                          invalidation["fromDigest"])
    if contracts.requirement_binding_problems(record, start):
        return None
    if invalidates(invalidation, task_id, criterion_id):
        return None
    target = contracts.requirement_binding(invalidation["toRevision"], invalidation["toDigest"])
    if evidencecheck.DIGEST_FIELD in record:
        return evidencecheck.bind(record, target)
    out = dict(record)
    out.update(target)
    return out


def _bump(ledger, scope_sha=None):
    """Move to the next requirement revision and rebind the standing questions."""
    old = binding(ledger)
    if scope_sha is not None:
        ledger["scopeDigest"] = scope_sha
    ledger["requirementRevision"] += 1
    ledger["requirementDigest"] = requirement_digest(ledger["scopeDigest"], ledger["questions"])
    for item in ledger["questions"]:
        if item["status"] in (OPEN, ANSWERED):
            item["requirement_revision"] = ledger["requirementRevision"]
            item["requirement_digest"] = ledger["requirementDigest"]
    return old


def _invalidation(ledger, old, reason, questions, extra_tasks=(), extra_criteria=(),
                  scope_wide=False, at=""):
    tasks, criteria = set(extra_tasks), set(extra_criteria)
    for item in questions:
        if not item["affected_tasks"]:
            scope_wide = True
        tasks.update(item["affected_tasks"])
        criteria.update(item["affected_verification_criteria"])
    entry = {"reason": reason, "at": at,
             "fromRevision": old[contracts.BINDING_KEYS[0]],
             "fromDigest": old[contracts.BINDING_KEYS[1]],
             "toRevision": ledger["requirementRevision"],
             "toDigest": ledger["requirementDigest"],
             "questions": sorted(q["question_id"] for q in questions),
             "tasks": [WILDCARD] if scope_wide else sorted(tasks),
             "criteria": [WILDCARD] if scope_wide else sorted(criteria),
             "artifacts": ["plans", "task packets", "approvals", "acceptance evidence"]}
    ledger["invalidations"].append(entry)
    return copy.deepcopy(entry)


# Answers

def _option_ids(item):
    return {o if isinstance(o, str) else o["option_id"] for o in item["options"]} | {
        o["label"] for o in item["options"] if isinstance(o, dict)}


def answer_problems(ledger, submission):
    """Why one submitted answer cannot be recorded. Empty means it can."""
    if not isinstance(submission, dict):
        return ["an answer is not an object"]
    found = ["answer has unknown key %s" % k for k in sorted(set(submission) - ANSWER_KEYS)]
    found += ["answer needs %s" % k for k in sorted(ANSWER_KEYS - set(submission))]
    if found:
        return found
    ident = submission["question_id"]
    item = question(ledger, ident)
    if item is None:
        return ["question %s is not in the ledger" % ident]
    if item["status"] not in (OPEN, ANSWERED):
        return ["question %s is %s and cannot be answered" % (ident, item["status"])]
    found += ["question %s: %s" % (ident, p) for p in contracts.requirement_binding_problems(
        submission, binding(ledger), keys=("requirement_revision", "requirement_digest"))]
    by, role = submission["answered_by"], submission["respondent_role"]
    who = respondent_problems(by)
    if who:
        return found + who
    allowed = ledger["respondents"].get(by)
    if allowed is None:
        return found + ["respondent %s is not an authorized owner or delegated architect" % by]
    if role not in contracts.RESPONDENT_ROLES:
        found.append("respondent role must be owner or delegated_architect")
    elif role != allowed["role"]:
        found.append("respondent %s holds the role %s and cannot answer as %s"
                     % (by, allowed["role"], role))
    if allowed["role"] == DELEGATED_ARCHITECT and by != item["authorized_respondent"] and (
            allowed["categories"] is not None and item["category"] not in allowed["categories"]):
        found.append("respondent %s is not delegated to decide %s" % (by, item["category"]))
    found += _answer_value_problems(item, submission["answer"])
    return found


def _find_option(item, chosen):
    """`(option_id, label)` of the option named by `chosen`, or None.

    An option is named by its option_id or, failing that, by its label. A
    plain text option is its own id and label.
    """
    options = item["options"]
    for option in options:
        if isinstance(option, str) and option == chosen:
            return option, option
        if isinstance(option, dict) and option.get("option_id") == chosen:
            return option["option_id"], option.get("label")
    for option in options:
        if isinstance(option, dict) and option.get("label") == chosen:
            return option["option_id"], option.get("label")
    return None


def normalize_answer(item, answer):
    """The answer as it is stored: trimmed text, or `{"option_id", "text"}` with both keys.

    A chosen option is stored under its own option_id. When no text is given,
    the text is the option's label, so a stored option answer always reads as
    a sentence. Call it only on an answer `answer_problems` accepted.
    """
    if isinstance(answer, str):
        return answer.strip()
    chosen, text = answer.get("option_id"), answer.get("text")
    text = text.strip() if isinstance(text, str) and text.strip() else None
    if isinstance(chosen, str) and chosen.strip():
        option_id, label = _find_option(item, chosen.strip())
        if text is None:
            text = (label or "").strip() or option_id
        return {"option_id": option_id, "text": text}
    return {"option_id": None, "text": text}


def _answer_value_problems(item, answer):
    if isinstance(answer, str):
        if not answer.strip():
            return ["the answer is empty"]
        chosen = answer.strip()
    elif isinstance(answer, dict) and set(answer) <= {"option_id", "text"}:
        chosen, text = answer.get("option_id"), answer.get("text")
        if chosen is not None and not isinstance(chosen, str):
            return ["the answer option is not text"]
        if text is not None and not isinstance(text, str):
            return ["the answer text is not text"]
        if not ((chosen or "").strip() or (text or "").strip()):
            return ["the answer is empty"]
        chosen = chosen.strip() if chosen is not None and chosen.strip() else None
        if chosen is not None:
            if not item["options"]:
                return ["option %s cannot be chosen: question %s has no options"
                        % (chosen, item["question_id"])]
            if _find_option(item, chosen) is None:
                ids = sorted(o if isinstance(o, str) else o["option_id"]
                             for o in item["options"])
                return ["option %s is not one of the question's options; question %s offers %s"
                        % (chosen, item["question_id"], ", ".join(ids))]
        problems = contracts.field_problems("clarification", "answer",
                                            normalize_answer(item, answer))
        if problems:
            return ["the answer cannot be stored: %s" % "; ".join(problems)]
    else:
        return ["the answer must be text or an object with option_id and text"]
    options = _option_ids(item)
    if not item["allow_custom_answer"] and chosen not in options:
        return ["the answer must be one of the options: %s" % ", ".join(sorted(options))]
    return []


def apply_answers(ledger, submissions, *, now):
    """`(ledger, invalidation)` after recording a batch of answers, all or none.

    Every answer must name an open or answered question, the current
    requirement revision and digest, an authorized respondent in their true
    role and a valid answer. A question answered before is revised: the
    earlier answer stays in the history as superseded. The requirement
    revision moves on once for the batch and the returned invalidation names
    the tasks and criteria the answers touch.
    """
    _check_time(now)
    if not isinstance(submissions, list) or not submissions:
        raise ClarificationError(["no answer was given"])
    problems = []
    seen = set()
    for submission in submissions:
        problems += answer_problems(ledger, submission)
        ident = submission.get("question_id") if isinstance(submission, dict) else None
        if ident in seen:
            problems.append("question %s is answered twice in one batch" % ident)
        seen.add(ident)
    if problems:
        raise ClarificationError(problems)
    out = copy.deepcopy(ledger)
    touched = []
    for submission in submissions:
        item = question(out, submission["question_id"])
        if item["status"] == ANSWERED:
            _event(out, "answer_superseded", now, item)
        item.update(status=ANSWERED, answer=normalize_answer(item, submission["answer"]),
                    answered_by=submission["answered_by"],
                    respondent_role=submission["respondent_role"], answer_timestamp=now,
                    answer_revision=(item["answer_revision"] or 0) + 1)
        touched.append(item)
    old = _bump(out)
    for item in touched:
        _event(out, "answered", now, item)
    invalidation = _invalidation(out, old, "answers recorded", touched, at=now)
    return out, invalidation


def record_answer(ledger, submission, *, now):
    """`apply_answers` for one answer."""
    return apply_answers(ledger, [submission], now=now)


# Requirement revisions

def revise_requirements(ledger, scope, *, now, analyzer=None):
    """`(ledger, invalidation)` after the requirements changed.

    Questions about a changed, added or removed requirement, and questions
    tied to no requirement, lose their standing: an answered one becomes `invalidated`, an
    open one `superseded`; both stay in the history. The changed scope is
    checked again and new questions are asked. The invalidation names every
    task and criterion of the changed requirements and of the questions that
    lost their standing. With no change the ledger is returned unchanged and
    the invalidation is None.
    """
    _check_time(now)
    normalized = normalize_scope(scope)
    scope_sha = scope_digest(normalized)
    if scope_sha == ledger["scopeDigest"]:
        return copy.deepcopy(ledger), None
    out = copy.deepcopy(ledger)
    before, after = out["unitDigests"], unit_digests(normalized)
    changed = {u for u in set(before) | set(after) if before.get(u) != after.get(u)}
    targets = dict(out.get("unitTargets", {}))
    targets.update(_unit_targets(normalized))
    lost = []
    for item in out["questions"]:
        if item["status"] not in (OPEN, ANSWERED):
            continue
        if item["requirement_ids"] and not set(item["requirement_ids"]) & changed:
            continue
        _event(out, "question_%s" % (INVALIDATED if item["status"] == ANSWERED
                                     else SUPERSEDED), now, item)
        item["status"] = INVALIDATED if item["status"] == ANSWERED else SUPERSEDED
        lost.append(item)
    old = _bump(out, scope_sha)
    out["unitDigests"], out["unitTargets"] = after, _unit_targets(normalized)
    out["decisionCategories"] = _decision_categories(normalized)
    tasks, criteria, scope_wide = set(), set(), False
    for unit in changed:
        target = targets.get(unit, {"tasks": [], "criteria": []})
        if not target["tasks"]:
            scope_wide = True
        tasks.update(target["tasks"])
        criteria.update(target["criteria"])
    _event(out, "requirements_revised", now, changedRequirements=sorted(changed))
    fresh, rejected = detect_questions(scope, run_id=out["runId"], binding=binding(out),
                                       respondent=out["defaultRespondent"], analyzer=analyzer,
                                       existing=out["questions"])
    _check_assignees(fresh, out["respondents"])
    out["rejectedFindings"] = rejected
    for item in fresh:
        out["questions"].append(item)
        _event(out, "asked", now, item)
    # Work may have relied on an answer, never on an open question, so only
    # invalidated answers widen the set; superseded questions are listed.
    relied = [q for q in lost if q["status"] == INVALIDATED]
    invalidation = _invalidation(out, old, "requirements revised", relied, tasks, criteria,
                                 scope_wide, at=now)
    for entry in (invalidation, out["invalidations"][-1]):
        entry["changedRequirements"] = sorted(changed)
        entry["questions"] = sorted(q["question_id"] for q in lost)
    return out, invalidation


# Engineering defaults

def engineering_decision_problems(decision):
    """Shape problems of an engineering default. Empty means it can be recorded."""
    if not isinstance(decision, dict):
        return ["an engineering decision is not an object"]
    found = ["engineering decision has unknown key %s" % k
             for k in sorted(set(decision) - DECISION_KEYS)]
    if not (isinstance(decision.get("decision_id"), str)
            and contracts.IDENT.match(decision["decision_id"])):
        found.append("engineering decision needs a usable decision_id")
    for key in ("topic", "default_choice", "rationale"):
        if not (isinstance(decision.get(key), str) and decision[key].strip()):
            found.append("engineering decision needs %s" % key)
    if decision.get("alters_product_behavior") is not False:
        found.append("an engineering default must not alter product behaviour; a choice "
                     "that does is a business question for the owner")
    category = decision.get("category")
    if category is not None and category not in CATEGORIES:
        found.append("engineering decision names an unknown category")
    return found


def business_categories(ledger):
    """Categories the owner decides in this ledger: those of open or answered
    questions and of decisions stated in the scope."""
    taken = {q["category"] for q in ledger["questions"] if q["status"] in (OPEN, ANSWERED)}
    return taken | set(ledger.get("decisionCategories", []))


def record_engineering_decision(ledger, decision, *, now):
    """A new ledger with a technical default recorded under project conventions.

    The default is kept apart from business answers: it never answers a
    question, never changes the requirement digest and never becomes a
    requirement.
    """
    _check_time(now)
    problems = engineering_decision_problems(decision)
    if problems:
        raise ClarificationError(problems)
    if any(d["decision_id"] == decision.get("decision_id")
           for d in ledger["engineeringDecisions"]):
        problems.append("engineering decision %s is already recorded" % decision["decision_id"])
    category = decision.get("category")
    if category is not None and category in business_categories(ledger):
        problems.append("engineering decision %s falls under %s, which the owner decides "
                        "through a question or a scope decision; it cannot be a default"
                        % (decision["decision_id"], category))
    if problems:
        raise ClarificationError(problems)
    out = copy.deepcopy(ledger)
    entry = {k: decision.get(k) for k in DECISION_KEYS}
    entry["alters_product_behavior"] = False
    entry["recordedAt"] = now
    out["engineeringDecisions"].append(entry)
    _event(out, "engineering_decision", now, decisionId=entry["decision_id"])
    return out


def summary(ledger):
    """Counts and ids for a run record: no question text."""
    def ids(status, blocking=None):
        return sorted(q["question_id"] for q in ledger["questions"] if q["status"] == status
                      and (blocking is None or q["blocking"] == blocking))
    return {"requirementRevision": ledger["requirementRevision"],
            "requirementDigest": ledger["requirementDigest"],
            "waitingForInput": waiting_for_input(ledger),
            "openBlocking": ids(OPEN, True), "openNonBlocking": ids(OPEN, False),
            "answered": ids(ANSWERED), "invalidated": ids(INVALIDATED),
            "superseded": ids(SUPERSEDED),
            "answeredBy": {q["question_id"]: {"by": q["answered_by"],
                                              "role": q["respondent_role"]}
                           for q in ledger["questions"] if q["status"] == ANSWERED},
            "engineeringDecisions": len(ledger["engineeringDecisions"]),
            "invalidations": len(ledger["invalidations"])}
