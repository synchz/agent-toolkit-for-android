"""Deterministic orchestration patterns P1 and P2.

Each pattern is a small engine that takes plain data and the callables that
do the specialist work, and returns a record of every step and why it
stopped. The callables are where a model session would sit; the engines
decide only order, stop rules and gates, so the same inputs always give the
same record:

    P1 evaluator_optimizer     evaluate -> refine until a score threshold is
                               reached or max_iterations is spent
    P1 generator_critic        generate -> critique -> revise; an approval
                               gate stays closed while a blocking defect is
                               open
    P1 mapreduce               a mapper over independent shards (no shared
                               path), outputs ordered by shard id, one reducer
    P2 blackboard              specialists read a versioned board and append
                               keyed entries until a round changes nothing or
                               the round limit is reached
    P2 hierarchical_team       a lead splits a task into bounded packets for
                               sub-teams and synthesizes their results
    P2 adaptive_model_routing  complexity, risk and a token budget pick the
                               fast, balanced or deep model tier, with the
                               reasons and a budget guardrail
    P2 consensus_and_voting    voters cast ballots on one proposal; a quorum,
                               a weighted share threshold and a tie breaker
                               decide whether a choice wins
    P2 peer_to_peer_collaboration
                               peers without a lead exchange messages and
                               update shared artifacts in bounded rounds
                               until enough peers converge, a round is
                               quiet, or a message or round budget is spent

run_spec() runs any pattern from a JSON spec whose specialist answers are
scripted, the way the stub runtime answers from a script, so the patterns can
be exercised from the command line and in tests without a model.
select_pattern() routes a task description to a pattern.

This is a workflow module: standard library only, no file or network access.
"""

from __future__ import annotations

import copy
import json
import math

SCHEMA_VERSION = 1
PATTERNS = {
    "evaluator_optimizer": {
        "priority": "P1", "summary": "iterate evaluate and refine until a score threshold",
        "stop": "score >= threshold, or max_iterations reached, or no candidate change",
        "roles": ["optimizer", "evaluator"]},
    "generator_critic": {
        "priority": "P1", "summary": "generate, critique with a structured defect list, revise",
        "stop": "approved (no blocking defect), or max_rounds reached with the gate closed",
        "roles": ["generator", "critic"]},
    "mapreduce": {
        "priority": "P1", "summary": "fan out over independent shards, reduce in shard order",
        "stop": "every shard mapped once; the reducer runs once",
        "roles": ["mapper", "reducer"]},
    "blackboard": {
        "priority": "P2", "summary": "specialists append keyed entries to a versioned board",
        "stop": "a round changes nothing (converged), or max_rounds reached",
        "roles": ["specialist"]},
    "hierarchical_team": {
        "priority": "P2", "summary": "a lead delegates bounded packets to sub-teams",
        "stop": "every packet answered once; the lead synthesizes once",
        "roles": ["lead", "sub-team"]},
    "adaptive_model_routing": {
        "priority": "P2", "summary": "pick a model tier from complexity, risk and budget",
        "stop": "one decision per task",
        "roles": ["router"]},
    "consensus_and_voting": {
        "priority": "P2", "summary": "voters cast weighted ballots on one proposal",
        "stop": "one ballot per voter; consensus when the quorum is met and one choice "
                "passes the share threshold, with a tie breaker for tied leaders",
        "roles": ["voter", "chair"]},
    "peer_to_peer_collaboration": {
        "priority": "P2", "summary": "peers exchange messages and update shared artifacts "
                                     "without a lead",
        "stop": "convergence_quorum peers converged, a quiet round (quiescent), "
                "max_messages reached, or max_rounds reached",
        "roles": ["peer"]},
}
SEVERITIES = ("critical", "major", "minor", "info")
BLOCKING = ("critical", "major")
TIERS = {
    "fast": {"model": "haiku", "costFactor": 1.0},
    "balanced": {"model": "sonnet", "costFactor": 3.0},
    "deep": {"model": "opus", "costFactor": 5.0},
}
TIER_ORDER = ("fast", "balanced", "deep")
FAST_BELOW, DEEP_FROM = 0.35, 0.7
RISK_KEYWORDS = ("security", "migration", "release", "signing", "payment", "billing",
                 "credential", "database", "schema", "auth", "permission")
SENSITIVE_PATHS = ("AndroidManifest.xml", "network_security_config", "proguard", "keystore",
                   "/security/", "/migrations/", "schemas/", ".gradle.kts", "libs.versions.toml")
MAX_PACKET_CHARS = 4000
TIE_BREAKERS = ("reject", "lexicographical", "chair")
BROADCAST = "*"


class PatternError(Exception):
    """A spec or argument that cannot be used."""


def _limit(value, name, minimum=1, maximum=100):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise PatternError("%s must be an integer from %d to %d" % (name, minimum, maximum))
    return value


def _score(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise PatternError("a score must be a number from 0 to 1")
    return float(value)


# P1: evaluator-optimizer

def evaluator_optimizer(initial, evaluate, refine, threshold, max_iterations):
    """Evaluate the candidate; while the score is below threshold and
    iterations remain, refine it with the evaluator's feedback.

    evaluate(candidate) -> {"score": 0..1, "feedback": text}
    refine(candidate, feedback, iteration) -> new candidate
    The best candidate (highest score, earliest on a tie) is returned.
    """
    threshold = _score(threshold)
    _limit(max_iterations, "max_iterations")
    candidate, history, stop = initial, [], "max_iterations"
    for iteration in range(1, max_iterations + 1):
        verdict = evaluate(candidate)
        if not isinstance(verdict, dict):
            raise PatternError("the evaluator must answer an object")
        score = _score(verdict.get("score"))
        feedback = str(verdict.get("feedback", ""))
        history.append({"iteration": iteration, "candidate": candidate, "score": score,
                        "feedback": feedback})
        if score >= threshold:
            stop = "threshold"
            break
        if iteration == max_iterations:
            break
        refined = refine(candidate, feedback, iteration)
        if refined == candidate:
            stop = "no_change"
            break
        candidate = refined
    best = max(history, key=lambda h: (h["score"], -h["iteration"]))
    return {"pattern": "evaluator_optimizer", "stopReason": stop,
            "accepted": best["score"] >= threshold, "threshold": threshold,
            "iterations": len(history), "best": best, "history": history}


# P1: generator-critic

def _defects(value):
    if not isinstance(value, list):
        raise PatternError("the critic must answer a list of defects")
    out = []
    for index, item in enumerate(value):
        if not (isinstance(item, dict) and item.get("severity") in SEVERITIES
                and isinstance(item.get("message"), str) and item["message"].strip()):
            raise PatternError("defect %d needs a severity (%s) and a message"
                               % (index, ", ".join(SEVERITIES)))
        out.append({"id": str(item.get("id") or "D%d" % (index + 1)),
                    "severity": item["severity"], "message": item["message"].strip(),
                    "location": str(item.get("location", ""))})
    return sorted(out, key=lambda d: (SEVERITIES.index(d["severity"]), d["id"]))


def generator_critic(generate, critique, revise, max_rounds, blocking=BLOCKING):
    """generate() -> draft; critique(draft, round) -> [defect]; revise(draft,
    defects, round) -> draft. The gate opens when no defect of a blocking
    severity is open."""
    _limit(max_rounds, "max_rounds")
    if not set(blocking) <= set(SEVERITIES):
        raise PatternError("blocking severities must be among %s" % ", ".join(SEVERITIES))
    draft = generate()
    rounds = []
    approved = False
    for number in range(1, max_rounds + 1):
        defects = _defects(critique(draft, number))
        open_blocking = [d for d in defects if d["severity"] in blocking]
        rounds.append({"round": number, "draft": draft, "defects": defects,
                       "blocking": len(open_blocking)})
        if not open_blocking:
            approved = True
            break
        if number < max_rounds:
            draft = revise(draft, defects, number)
    return {"pattern": "generator_critic", "approved": approved,
            "gate": "open" if approved else "closed",
            "stopReason": "approved" if approved else "max_rounds",
            "final": draft, "rounds": rounds,
            "openDefects": rounds[-1]["defects"] if rounds else []}


# P1: map-reduce

def _overlap(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def mapreduce(shards, mapper, reducer):
    """shards: [{"id", "paths": [...], ...}]; mapper(shard) -> output;
    reducer([{"id", "output"}] in id order) -> result. Shards must have
    unique ids and share no path, so they are independent. A mapper that
    raises is recorded as a failed shard; the reducer sees the successful
    outputs and the failure list."""
    if not isinstance(shards, list) or not shards:
        raise PatternError("mapreduce needs a nonempty list of shards")
    ids = [s.get("id") if isinstance(s, dict) else None for s in shards]
    if not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        raise PatternError("every shard needs a unique id")
    ordered = sorted(shards, key=lambda s: s["id"])
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            for pa in a.get("paths") or []:
                for pb in b.get("paths") or []:
                    if _overlap(pa, pb):
                        raise PatternError("shards %s and %s share %s; they are not "
                                           "independent" % (a["id"], b["id"], pa))
    outputs, failures = [], []
    for shard in ordered:
        try:
            outputs.append({"id": shard["id"], "output": mapper(shard)})
        except PatternError:
            raise
        except Exception as exc:  # noqa: BLE001 - a failed shard is recorded, not fatal
            failures.append({"id": shard["id"], "error": exc.__class__.__name__})
    result = reducer(outputs, failures)
    return {"pattern": "mapreduce", "shards": len(ordered), "mapped": outputs,
            "failures": failures, "complete": not failures, "result": result}


# P2: blackboard

class Board:
    """A versioned key-value board. Every change bumps the version; each
    entry keeps the version that wrote it and its author."""

    def __init__(self, initial=None):
        self.version = 0
        self.entries = {}
        self.log = []
        for key, value in sorted((initial or {}).items()):
            self.write(key, value, "initial")

    def snapshot(self):
        return {"version": self.version,
                "entries": {k: dict(v) for k, v in sorted(self.entries.items())}}

    def write(self, key, value, author, expected_version=None):
        """Apply one entry. Returns "applied", "unchanged" or "conflict" (the
        writer read an older version of this key)."""
        current = self.entries.get(key)
        if expected_version is not None and current is not None \
                and current["version"] != expected_version:
            self.log.append({"key": key, "author": author, "result": "conflict"})
            return "conflict"
        if current is not None and current["value"] == value:
            return "unchanged"
        self.version += 1
        self.entries[key] = {"value": value, "author": author, "version": self.version}
        self.log.append({"key": key, "author": author, "result": "applied",
                         "version": self.version})
        return "applied"


def blackboard(specialists, max_rounds, initial=None):
    """specialists: {name: fn(snapshot, round) -> [{"key", "value",
    "expectedVersion"?}]}. Specialists run in name order each round."""
    _limit(max_rounds, "max_rounds")
    if not isinstance(specialists, dict) or not specialists:
        raise PatternError("blackboard needs at least one specialist")
    board = Board(initial)
    rounds = []
    stop = "round_limit"
    for number in range(1, max_rounds + 1):
        changes = conflicts = 0
        for name in sorted(specialists):
            contributions = specialists[name](board.snapshot(), number) or []
            if not isinstance(contributions, list):
                raise PatternError("specialist %s must answer a list" % name)
            for item in contributions:
                if not (isinstance(item, dict) and isinstance(item.get("key"), str)
                        and item["key"]):
                    raise PatternError("specialist %s wrote an entry without a key" % name)
                result = board.write(item["key"], item.get("value"), name,
                                     item.get("expectedVersion"))
                changes += result == "applied"
                conflicts += result == "conflict"
        rounds.append({"round": number, "changes": changes, "conflicts": conflicts,
                       "version": board.version})
        if changes == 0:
            stop = "converged"
            break
    return {"pattern": "blackboard", "stopReason": stop, "converged": stop == "converged",
            "rounds": rounds, "board": board.snapshot(), "log": board.log}


# P2: hierarchical team

def hierarchical_team(task, decompose, teams, synthesize, max_packets=8,
                      max_packet_chars=MAX_PACKET_CHARS):
    """decompose(task) -> [{"id", "team", "goal", "allowedPaths"?}];
    teams: {team: fn(packet) -> result}; synthesize(task, results) -> final.
    Packets are bounded: at most max_packets, each goal at most
    max_packet_chars, each for a known team, and no two packets of different
    teams own a common path."""
    _limit(max_packets, "max_packets", 1, 64)
    packets = decompose(task)
    if not isinstance(packets, list) or not packets:
        raise PatternError("the lead must answer a nonempty list of packets")
    if len(packets) > max_packets:
        raise PatternError("the lead produced %d packets; at most %d are allowed"
                           % (len(packets), max_packets))
    seen = set()
    for packet in packets:
        if not (isinstance(packet, dict) and isinstance(packet.get("id"), str)
                and packet.get("team") in teams and isinstance(packet.get("goal"), str)):
            raise PatternError("a packet needs an id, a known team and a goal")
        if packet["id"] in seen:
            raise PatternError("packet %s is listed twice" % packet["id"])
        seen.add(packet["id"])
        if len(packet["goal"]) > max_packet_chars:
            raise PatternError("packet %s goal exceeds %d characters"
                               % (packet["id"], max_packet_chars))
    ordered = sorted(packets, key=lambda p: (p["team"], p["id"]))
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if a["team"] == b["team"]:
                continue
            for pa in a.get("allowedPaths") or []:
                for pb in b.get("allowedPaths") or []:
                    if _overlap(pa, pb):
                        raise PatternError("packets %s and %s of different teams share %s"
                                           % (a["id"], b["id"], pa))
    results = []
    for packet in ordered:
        results.append({"id": packet["id"], "team": packet["team"],
                        "result": teams[packet["team"]](dict(packet))})
    return {"pattern": "hierarchical_team", "packets": ordered, "results": results,
            "final": synthesize(task, results)}


# P2: adaptive model routing

def route_model(task, budget_units=None):
    """Pick a model tier for one task.

    task: {"files": n, "linesChanged": n, "dependencies": n, "paths": [...],
           "keywords": [...] or "goal": text, "estimatedTokens": n,
           "risk": "low"|"medium"|"high" (optional override)}
    budget_units: what is left of the budget in cost units, where a task
    costs estimatedTokens / 1000 times the tier's costFactor.

    Complexity and risk each give a score from 0 to 1; the larger decides
    the tier (fast below 0.35, deep from 0.7, balanced between). High risk
    never routes below balanced. When the budget cannot pay for the tier,
    the router steps down one tier at a time, but never below the risk
    floor; if even that does not fit, the decision is refused.
    """
    if not isinstance(task, dict):
        raise PatternError("a task must be an object")

    def number(key, default=0):
        value = task.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise PatternError("%s must be a number of at least 0" % key)
        return float(value)

    files, lines = number("files"), number("linesChanged")
    deps, tokens = number("dependencies"), number("estimatedTokens", 20000)
    paths = [p for p in task.get("paths") or [] if isinstance(p, str)]
    text = " ".join([str(task.get("goal", ""))] + [str(k) for k in task.get("keywords") or []])
    text = text.casefold()
    reasons = []
    complexity = min(1.0, 0.04 * files + lines / 1500.0 + 0.08 * deps + tokens / 400000.0)
    reasons.append("complexity %.2f from %d file(s), %d line(s), %d dependency(ies), "
                   "%d estimated token(s)" % (complexity, files, lines, deps, tokens))
    hits = sorted({k for k in RISK_KEYWORDS if k in text})
    sensitive = sorted({s for s in SENSITIVE_PATHS for p in paths if s in p})
    risk = min(1.0, 0.35 * len(hits) + 0.3 * len(sensitive))
    declared = task.get("risk")
    if declared is not None:
        if declared not in ("low", "medium", "high"):
            raise PatternError("risk must be low, medium or high")
        risk = max(risk, {"low": 0.0, "medium": 0.5, "high": 0.8}[declared])
        reasons.append("declared risk %s" % declared)
    if hits:
        reasons.append("risk keywords: %s" % ", ".join(hits))
    if sensitive:
        reasons.append("sensitive paths: %s" % ", ".join(sensitive))
    reasons.append("risk %.2f" % risk)
    score = max(complexity, risk)
    tier = "fast" if score < FAST_BELOW else ("deep" if score >= DEEP_FROM else "balanced")
    floor = "balanced" if risk >= 0.5 else "fast"
    if TIER_ORDER.index(tier) < TIER_ORDER.index(floor):
        tier = floor
    reasons.append("score %.2f selects %s" % (score, tier))
    chosen, downgraded, refused = tier, False, False
    cost = lambda name: round(tokens / 1000.0 * TIERS[name]["costFactor"], 4)
    if budget_units is not None:
        if isinstance(budget_units, bool) or not isinstance(budget_units, (int, float)):
            raise PatternError("budget_units must be a number")
        while cost(chosen) > budget_units:
            index = TIER_ORDER.index(chosen)
            if index == 0 or TIER_ORDER[index - 1] not in TIER_ORDER[
                    TIER_ORDER.index(floor):]:
                refused = True
                break
            chosen = TIER_ORDER[index - 1]
            downgraded = True
        if downgraded and not refused:
            reasons.append("budget of %.2f unit(s) cannot pay for %s; stepped down to %s"
                           % (budget_units, tier, chosen))
        if refused:
            reasons.append("budget of %.2f unit(s) cannot pay for %s at the risk floor %s; "
                           "refused" % (budget_units, chosen, floor))
    return {"pattern": "adaptive_model_routing", "tier": None if refused else chosen,
            "model": None if refused else TIERS[chosen]["model"], "requestedTier": tier,
            "riskFloor": floor, "score": round(score, 4), "complexity": round(complexity, 4),
            "risk": round(risk, 4), "estimatedCost": cost(chosen),
            "budgetUnits": budget_units, "downgraded": downgraded, "refused": refused,
            "rationale": reasons}


# P2: consensus and voting

def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PatternError("%s must be a number" % name)
    try:
        number = float(value)
    except OverflowError:
        raise PatternError("%s must be a finite number" % name) from None
    if not math.isfinite(number):
        raise PatternError("%s must be a finite number" % name)
    return number


def _ballot(name, value, weight):
    if not isinstance(value, dict):
        raise PatternError("voter %s must answer a ballot object" % name)
    abstain = value.get("abstain", False)
    if not isinstance(abstain, bool):
        raise PatternError("voter %s: abstain must be true or false" % name)
    choice = value.get("choice")
    if abstain:
        choice = None
    elif not (isinstance(choice, str) and choice.strip()):
        raise PatternError("voter %s must name a choice or abstain" % name)
    else:
        choice = choice.strip()
    rationale = value.get("rationale", "")
    if not isinstance(rationale, str):
        raise PatternError("voter %s: rationale must be text" % name)
    confidence = value.get("confidence")
    if confidence is not None:
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) \
                or not 0 <= confidence <= 1:
            raise PatternError("voter %s: confidence must be a number from 0 to 1" % name)
        confidence = float(confidence)
    return {"voter": name, "choice": choice, "abstain": abstain, "weight": weight,
            "rationale": rationale.strip(), "confidence": confidence}


def _weight_sum(ballots):
    try:
        total = math.fsum(b["weight"] for b in ballots)
    except OverflowError:
        total = math.inf
    if not math.isfinite(total):
        raise PatternError("the total weight of the ballots must be a finite number")
    return total


def _passes(share, threshold, strict):
    if strict and threshold < 1.0:
        return share > threshold
    return share >= threshold


def consensus_and_voting(voters, proposal, quorum=None, threshold=0.5, tie_breaker="reject",
                         chair=None, weights=None, strict_majority=True):
    """voters: {name: fn(proposal) -> {"choice", "rationale"?, "confidence"?,
    "abstain"?}}. Voters are asked once each, in name order.

    weights: {name: positive number}, default 1 for every voter.
    quorum: the least number of non-abstaining ballots, from 1 to the number
    of voters (default: a majority of voters, len // 2 + 1).
    A choice's share is its weight over the weight of all non-abstaining
    ballots. With strict_majority (the default) a choice passes when its share
    is greater than threshold; without it, when its share is at least
    threshold. A threshold of 1.0 always means unanimity: every non-abstaining
    ballot names the same choice.

    Every voter receives its own deep copy of the proposal, and the record
    returns a copy taken before voting, so a voter that changes its copy
    changes neither the other ballots nor the record.

    The decision, in order: no quorum -> "no_quorum". Otherwise the leaders
    are the choices whose weight equals the greatest weight within a relative
    tolerance of 1e-9 (so 0.1 + 0.2 ties 0.3). Several leaders are a tie,
    broken by tie_breaker: "reject" leaves it a tie, "lexicographical" picks
    the leader whose name sorts first, "chair" picks the leader the chair
    voted for (a chair who abstained or voted for another choice leaves it a
    tie). An unbroken tie -> "tie". The single or chosen leader wins when its
    share passes the rule ("consensus"), otherwise "no_majority".
    """
    if not isinstance(voters, dict) or not voters:
        raise PatternError("consensus_and_voting needs at least one voter")
    for name, fn in voters.items():
        if not (isinstance(name, str) and name.strip()) or not callable(fn):
            raise PatternError("every voter needs a name and a callable")
    names = sorted(voters)
    weights = {} if weights is None else weights
    if not isinstance(weights, dict):
        raise PatternError("weights must map voter names to positive numbers")
    for name, weight in weights.items():
        if name not in voters:
            raise PatternError("weight for unknown voter %s" % name)
        if _number(weight, "the weight of %s" % name) <= 0:
            raise PatternError("the weight of %s must be greater than 0" % name)
    if quorum is None:
        quorum = len(names) // 2 + 1
    _limit(quorum, "quorum", 1, len(names))
    threshold = _number(threshold, "threshold")
    if not 0 < threshold <= 1:
        raise PatternError("threshold must be greater than 0 and at most 1")
    if not isinstance(strict_majority, bool):
        raise PatternError("strict_majority must be true or false")
    if tie_breaker not in TIE_BREAKERS:
        raise PatternError("tie_breaker must be one of %s" % ", ".join(TIE_BREAKERS))
    if chair is not None and not (isinstance(chair, str) and chair in voters):
        raise PatternError("the chair %s is not a voter" % chair)
    if tie_breaker == "chair" and chair is None:
        raise PatternError("the chair tie breaker needs a chair")

    snapshot = copy.deepcopy(proposal)
    ballots = [_ballot(name, voters[name](copy.deepcopy(snapshot)),
                       float(weights.get(name, 1)))
               for name in names]
    active = [b for b in ballots if not b["abstain"]]
    active_weight = _weight_sum(active)
    tally, exact = {}, {}
    for choice in sorted({b["choice"] for b in active}):
        chosen = [b for b in active if b["choice"] == choice]
        exact[choice] = _weight_sum(chosen)
        tally[choice] = {"votes": len(chosen), "weight": round(exact[choice], 6),
                         "share": round(exact[choice] / active_weight, 6)}
    quorum_met = len(active) >= quorum
    winner, broken_by = None, None
    if not quorum_met:
        stop = "no_quorum"
    else:
        # Weights compare with a relative tolerance and no absolute floor, so
        # float sums such as 0.1 + 0.2 and 0.3 tie while tiny weights such as
        # 1e-10 and 2e-10 do not; the threshold compares the unrounded share.
        top = max(exact.values())
        leaders = [choice for choice in tally
                   if math.isclose(exact[choice], top, rel_tol=1e-9, abs_tol=0.0)]
        candidate = leaders[0] if len(leaders) == 1 else None
        if candidate is None and tie_breaker == "lexicographical":
            candidate, broken_by = leaders[0], "lexicographical"
        elif candidate is None and tie_breaker == "chair":
            vote = next(b["choice"] for b in ballots if b["voter"] == chair)
            if vote in leaders:
                candidate, broken_by = vote, "chair"
        if candidate is None:
            stop = "tie"
        elif threshold >= 1.0 and len(exact) > 1:
            # Unanimity counts ballots, not a float share that can round a
            # small dissenting weight away.
            stop, broken_by = "no_majority", None
        elif _passes(exact[candidate] / active_weight, threshold, strict_majority):
            winner, stop = candidate, "consensus"
        else:
            stop, broken_by = "no_majority", None
    strict = strict_majority and threshold < 1.0
    return {"schemaVersion": SCHEMA_VERSION, "pattern": "consensus_and_voting",
            "proposal": snapshot, "ballots": ballots, "tally": tally, "quorum": quorum,
            "voters": len(names), "activeVoters": len(active), "quorumMet": quorum_met,
            "threshold": threshold, "strictMajority": strict_majority,
            "rule": "share %s %g" % (">" if strict else ">=", threshold),
            "tieBreaker": tie_breaker, "chair": chair, "tieBrokenBy": broken_by,
            "winner": winner, "consensus": winner is not None,
            "dissenters": sorted(b["voter"] for b in active
                                 if winner is not None and b["choice"] != winner),
            "abstentions": sorted(b["voter"] for b in ballots if b["abstain"]),
            "stopReason": stop}


# P2: peer-to-peer collaboration

def _message(item, sender, peers, where):
    if not isinstance(item, dict):
        raise PatternError("%s: a message must be an object" % where)
    to = item.get("to")
    if not isinstance(to, str) or (to != BROADCAST and to not in peers):
        raise PatternError("%s: a message must go to a known peer or %s" % (where, BROADCAST))
    if to == sender:
        raise PatternError("%s: a peer cannot address a message to itself" % where)
    body = item.get("body")
    if not (isinstance(body, str) and body.strip()):
        raise PatternError("%s: a message needs a nonempty body" % where)
    if len(body) > MAX_PACKET_CHARS:
        raise PatternError("%s: a message body exceeds %d characters" % (where, MAX_PACKET_CHARS))
    kind = item.get("kind", "note")
    if not (isinstance(kind, str) and kind.strip()):
        raise PatternError("%s: a message kind must be nonempty text" % where)
    return {"from": sender, "to": to, "kind": kind.strip(), "body": body.strip()}


def peer_to_peer_collaboration(peers, topic, max_rounds=4, max_messages=32,
                               convergence_quorum=None, initial_artifacts=None,
                               initial_messages=None):
    """peers: {name: fn(inbox, artifacts, round) -> {"messages"?: [{"to",
    "body", "kind"?}], "artifacts"?: {key: value}, "converged"?: bool}}.

    There is no lead. Each round every peer runs once, in name order. A
    peer's inbox holds the messages of the previous round addressed to it or
    broadcast to "*" by another peer; round 1 gets initial_messages. Each
    peer sees a copy of the artifacts as they were at the start of the round,
    so the order of peers within a round changes only which write to the
    same key lands last. A message goes to a known peer other than the
    sender, or to "*", and its body has at most MAX_PACKET_CHARS characters.

    Stop rules, checked in this order:
    "message_budget" - a peer tried to send a message beyond max_messages;
        the messages that fit are kept, the rest are dropped and counted,
        and the round ends after that peer (not converged);
    "converged" - at least convergence_quorum peers (default: all) answered
        converged true in the round;
    "quiescent" - the round sent no message and changed no artifact
        (converged: nothing is left to exchange);
    "max_rounds" - max_rounds ran without one of the above (not converged).
    Initial messages do not count against max_messages.
    """
    if not isinstance(peers, dict) or not peers:
        raise PatternError("peer_to_peer_collaboration needs at least one peer")
    for name, fn in peers.items():
        if not (isinstance(name, str) and name.strip()) or name == BROADCAST \
                or not callable(fn):
            raise PatternError("every peer needs a name other than %s and a callable"
                               % BROADCAST)
    names = sorted(peers)
    _limit(max_rounds, "max_rounds")
    _limit(max_messages, "max_messages", 1, 1000)
    if convergence_quorum is None:
        convergence_quorum = len(names)
    _limit(convergence_quorum, "convergence_quorum", 1, len(names))
    initial_artifacts = {} if initial_artifacts is None else initial_artifacts
    if not isinstance(initial_artifacts, dict) or not all(
            isinstance(k, str) and k for k in initial_artifacts):
        raise PatternError("initial artifacts must map nonempty keys to values")
    initial_messages = [] if initial_messages is None else initial_messages
    if not isinstance(initial_messages, list):
        raise PatternError("initial messages must be a list")
    artifacts = copy.deepcopy(initial_artifacts)
    artifact_log, version = [], 0
    messages = []
    for index, item in enumerate(initial_messages):
        sender = item.get("from", "initial") if isinstance(item, dict) else None
        if not (isinstance(sender, str) and sender):
            raise PatternError("initial message %d needs a sender name" % index)
        message = _message(item, sender, peers, "initial message %d" % index)
        messages.append(dict(message, id="M0.%d" % (index + 1), round=0))
    sent = dropped = 0
    rounds = []
    stop, converged_peers = "max_rounds", []
    for number in range(1, max_rounds + 1):
        start = copy.deepcopy(artifacts)
        delivered = [m for m in messages if m["round"] == number - 1]
        round_sent = changes = 0
        converged_peers, ran = [], []
        budget_hit = False
        for name in names:
            inbox = [dict(m) for m in delivered
                     if m["to"] == name or (m["to"] == BROADCAST and m["from"] != name)]
            answer = peers[name](inbox, copy.deepcopy(start), number)
            answer = {} if answer is None else answer
            if not isinstance(answer, dict):
                raise PatternError("peer %s must answer an object" % name)
            where = "peer %s round %d" % (name, number)
            outgoing = answer.get("messages")
            outgoing = [] if outgoing is None else outgoing
            if not isinstance(outgoing, list):
                raise PatternError("%s: messages must be a list" % where)
            outgoing = [_message(item, name, peers, where) for item in outgoing]
            updates = answer.get("artifacts")
            updates = {} if updates is None else updates
            if not isinstance(updates, dict) or not all(
                    isinstance(k, str) and k for k in updates):
                raise PatternError("%s: artifacts must map nonempty keys to values" % where)
            flag = answer.get("converged", False)
            if not isinstance(flag, bool):
                raise PatternError("%s: converged must be true or false" % where)
            ran.append(name)
            for key in sorted(updates):
                if key in artifacts and artifacts[key] == updates[key]:
                    continue
                version += 1
                artifacts[key] = copy.deepcopy(updates[key])
                artifact_log.append({"key": key, "author": name, "round": number,
                                     "version": version})
                changes += 1
            for message in outgoing:
                if sent >= max_messages:
                    budget_hit = True
                    dropped += 1
                    continue
                sent += 1
                round_sent += 1
                messages.append(dict(message, id="M%d" % sent, round=number))
            if flag:
                converged_peers.append(name)
            if budget_hit:
                break
        rounds.append({"round": number, "peers": ran, "messages": round_sent,
                       "artifactChanges": changes, "convergedPeers": converged_peers,
                       "artifactVersion": version})
        if budget_hit:
            stop = "message_budget"
            break
        if len(converged_peers) >= convergence_quorum:
            stop = "converged"
            break
        if round_sent == 0 and changes == 0:
            stop = "quiescent"
            break
    return {"schemaVersion": SCHEMA_VERSION, "pattern": "peer_to_peer_collaboration",
            "topic": topic, "peers": names, "rounds": rounds, "messages": messages,
            "messageCount": sent, "maxMessages": max_messages, "droppedMessages": dropped,
            "maxRounds": max_rounds, "artifacts": {k: artifacts[k] for k in sorted(artifacts)},
            "artifactVersion": version, "artifactLog": artifact_log,
            "convergenceQuorum": convergence_quorum, "convergedPeers": converged_peers,
            "converged": stop in ("converged", "quiescent"), "stopReason": stop}


# Pattern selection

def _count(task, key):
    value = task.get(key)
    if value is None:
        return 0
    if not isinstance(value, (list, dict)):
        raise PatternError("%s must be a list" % key)
    return len(value)


def select_pattern(task):
    """(pattern, reason) for a task description:
    {"shards": [...]} -> mapreduce; {"teams": [...]} -> hierarchical_team;
    {"specialists": [...]} -> blackboard; {"approvalGate": true} ->
    generator_critic; {"scoreThreshold": x} -> evaluator_optimizer;
    {"voters": [...]} or {"voting": true} -> consensus_and_voting;
    {"peers": [...]} or {"peerCollaboration": true} ->
    peer_to_peer_collaboration; otherwise adaptive_model_routing for a single
    task. The first rule that matches wins, in this order."""
    if not isinstance(task, dict):
        raise PatternError("a task must be an object")
    if _count(task, "shards") > 1:
        return "mapreduce", "independent shards can be processed apart and reduced"
    if _count(task, "teams") > 1:
        return "hierarchical_team", "several sub-teams need bounded packets from a lead"
    if _count(task, "specialists") > 1:
        return "blackboard", "several specialists contribute to one shared state"
    if task.get("approvalGate"):
        return "generator_critic", "the output needs a critic's approval gate"
    if task.get("scoreThreshold") is not None:
        return "evaluator_optimizer", "the output is scored against a threshold"
    if _count(task, "voters") > 1 or task.get("voting"):
        return "consensus_and_voting", "several voters decide one proposal by ballot"
    if _count(task, "peers") > 1 or task.get("peerCollaboration"):
        return "peer_to_peer_collaboration", "several peers collaborate without a lead"
    return "adaptive_model_routing", "a single task: choose its model tier"


# Scripted runs (command line and tests)

def _script(spec, key, default=None):
    value = spec.get(key, default)
    if value is None:
        raise PatternError("the spec needs %s" % key)
    return value


def _cycle(values, name):
    if not isinstance(values, list) or not values:
        raise PatternError("the spec needs a nonempty list %s" % name)
    state = {"i": 0}

    def take():
        value = values[min(state["i"], len(values) - 1)]
        state["i"] += 1
        return value
    return take


def run_spec(name, spec):
    """Run pattern `name` with scripted specialist answers from `spec`.

    evaluator_optimizer: initial, threshold, maxIterations, evaluations
        [{score, feedback}], refinements [candidate]
    generator_critic: draft, maxRounds, critiques [[defect]], revisions [draft]
    mapreduce: shards [{id, paths, output}], reduce "sum"|"concat"|"merge"
    blackboard: maxRounds, initial {}, specialists {name: [[entry] per round]}
    hierarchical_team: task, packets [{id, team, goal, allowedPaths}],
        answers {packet id: result}, maxPackets
    adaptive_model_routing: task {...}, budgetUnits
    consensus_and_voting: proposal, voters {name: ballot or choice text},
        quorum, threshold, tieBreaker, chair, weights {name: n}, strictMajority
    peer_to_peer_collaboration: topic, peers {name: [response per round]},
        maxRounds, maxMessages, convergenceQuorum, initialArtifacts {},
        initialMessages [{from, to, body, kind}]
    """
    if name not in PATTERNS:
        raise PatternError("unknown pattern (choose from %s)" % ", ".join(sorted(PATTERNS)))
    if not isinstance(spec, dict):
        raise PatternError("the spec must be an object")
    if name == "evaluator_optimizer":
        evaluations = _cycle(_script(spec, "evaluations"), "evaluations")
        refinements = _cycle(spec.get("refinements") or [spec.get("initial")], "refinements")
        return evaluator_optimizer(_script(spec, "initial"), lambda c: evaluations(),
                                   lambda c, f, i: refinements(),
                                   _script(spec, "threshold"), _script(spec, "maxIterations", 3))
    if name == "generator_critic":
        critiques = _cycle(_script(spec, "critiques"), "critiques")
        revisions = _cycle(spec.get("revisions") or [spec.get("draft")], "revisions")
        return generator_critic(lambda: _script(spec, "draft"), lambda d, r: critiques(),
                                lambda d, defects, r: revisions(), _script(spec, "maxRounds", 3))
    if name == "mapreduce":
        how = spec.get("reduce", "concat")
        reducers = {
            "sum": lambda outs, fails: sum(float(o["output"]) for o in outs),
            "concat": lambda outs, fails: [o["output"] for o in outs],
            "merge": lambda outs, fails: {k: v for o in outs
                                          for k, v in sorted(dict(o["output"]).items())},
        }
        if how not in reducers:
            raise PatternError("reduce must be sum, concat or merge")
        return mapreduce(_script(spec, "shards"), lambda s: s.get("output"), reducers[how])
    if name == "blackboard":
        scripts = _script(spec, "specialists")
        if not isinstance(scripts, dict):
            raise PatternError("specialists must map names to per-round entry lists")

        def specialist(rounds):
            return lambda snapshot, number: (rounds[number - 1]
                                             if number - 1 < len(rounds) else [])
        return blackboard({k: specialist(v) for k, v in scripts.items()},
                          _script(spec, "maxRounds", 5), spec.get("initial"))
    if name == "hierarchical_team":
        packets = _script(spec, "packets")
        answers = spec.get("answers") or {}
        teams = {p.get("team"): (lambda packet: answers.get(packet["id"], "done"))
                 for p in packets if isinstance(p, dict)}
        return hierarchical_team(
            spec.get("task", ""), lambda task: packets, teams,
            lambda task, results: {"task": task,
                                    "summary": ["%s: %s" % (r["id"], json.dumps(
                                        r["result"], sort_keys=True)) for r in results]},
            spec.get("maxPackets", 8))
    if name == "consensus_and_voting":
        ballots = _script(spec, "voters")
        if not isinstance(ballots, dict):
            raise PatternError("voters must map names to a ballot or a choice")

        def voter(ballot):
            ballot = {"choice": ballot} if isinstance(ballot, str) else ballot
            return lambda proposal: ballot
        return consensus_and_voting(
            {k: voter(v) for k, v in ballots.items()}, spec.get("proposal", ""),
            quorum=spec.get("quorum"), threshold=spec.get("threshold", 0.5),
            tie_breaker=spec.get("tieBreaker", "reject"), chair=spec.get("chair"),
            weights=spec.get("weights"), strict_majority=spec.get("strictMajority", True))
    if name == "peer_to_peer_collaboration":
        scripts = _script(spec, "peers")
        if not isinstance(scripts, dict) or not all(isinstance(v, list)
                                                    for v in scripts.values()):
            raise PatternError("peers must map names to per-round response lists")

        def peer(responses):
            return lambda inbox, artifacts, number: (responses[number - 1]
                                                     if number - 1 < len(responses) else {})
        return peer_to_peer_collaboration(
            {k: peer(v) for k, v in scripts.items()}, spec.get("topic", ""),
            max_rounds=spec.get("maxRounds", 4), max_messages=spec.get("maxMessages", 32),
            convergence_quorum=spec.get("convergenceQuorum"),
            initial_artifacts=spec.get("initialArtifacts"),
            initial_messages=spec.get("initialMessages"))
    return route_model(_script(spec, "task"), spec.get("budgetUnits"))


def render(result):
    """Text lines of a pattern record."""
    name = result.get("pattern")
    lines = ["pattern %s" % name]
    if name == "evaluator_optimizer":
        lines.append("stop %s after %d iteration(s), best score %.2f (threshold %.2f)"
                     % (result["stopReason"], result["iterations"], result["best"]["score"],
                        result["threshold"]))
    elif name == "generator_critic":
        lines.append("gate %s after %d round(s), %d open defect(s)"
                     % (result["gate"], len(result["rounds"]), len(result["openDefects"])))
    elif name == "mapreduce":
        lines.append("mapped %d of %d shard(s), result %s"
                     % (len(result["mapped"]), result["shards"],
                        json.dumps(result["result"], sort_keys=True)))
    elif name == "blackboard":
        lines.append("stop %s after %d round(s), board version %d"
                     % (result["stopReason"], len(result["rounds"]),
                        result["board"]["version"]))
    elif name == "hierarchical_team":
        lines.append("%d packet(s) delegated" % len(result["packets"]))
        lines += ["packet %s -> %s" % (p["id"], p["team"]) for p in result["packets"]]
    elif name == "adaptive_model_routing":
        lines.append("tier %s model %s" % (result["tier"] or "refused",
                                           result["model"] or "none"))
        lines += ["why %s" % reason for reason in result["rationale"]]
    elif name == "consensus_and_voting":
        lines.append("stop %s, winner %s, %d of %d voter(s) active, quorum %d %s, rule %s"
                     % (result["stopReason"], result["winner"] or "none",
                        result["activeVoters"], result["voters"], result["quorum"],
                        "met" if result["quorumMet"] else "not met", result["rule"]))
        lines += ["choice %s votes %d weight %g share %.4f"
                  % (choice, entry["votes"], entry["weight"], entry["share"])
                  for choice, entry in result["tally"].items()]
        if result["tieBrokenBy"]:
            lines.append("tie broken by %s" % result["tieBrokenBy"])
        if result["dissenters"]:
            lines.append("dissenters %s" % ", ".join(result["dissenters"]))
        if result["abstentions"]:
            lines.append("abstentions %s" % ", ".join(result["abstentions"]))
    elif name == "peer_to_peer_collaboration":
        lines.append("stop %s after %d round(s), %d of %d message(s), %d artifact(s) "
                     "at version %d"
                     % (result["stopReason"], len(result["rounds"]), result["messageCount"],
                        result["maxMessages"], len(result["artifacts"]),
                        result["artifactVersion"]))
        lines.append("converged peers %d of %d needed: %s"
                     % (len(result["convergedPeers"]), result["convergenceQuorum"],
                        ", ".join(result["convergedPeers"]) or "none"))
        if result["droppedMessages"]:
            lines.append("dropped %d message(s) over the budget" % result["droppedMessages"])
    return lines
