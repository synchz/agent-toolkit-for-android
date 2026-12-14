"""Decide how background work should run, and check a migration chain.

`classify_work` turns the facts about one piece of background work into a
choice between a scoped coroutine, persistent scheduled work, a foreground
service and an exact alarm, and records why. It reads nothing from disk and
imports only the standard library. The names follow the Android platform; the
rules are a starting point that a person can overrule with a recorded reason.
"""

from __future__ import annotations

LIFETIMES = ("screen", "app-session", "survives-exit")
DEADLINES = ("none", "flexible", "exact")
NETWORKS = ("none", "any", "unmetered")
CHOICES = ("scoped-coroutine", "persistent-work", "foreground-service", "exact-alarm")
LONG_RUNNING_SECONDS = 600


def classify_work(lifetime, deadline, durable, user_visible, network="none",
                  battery_sensitive=False, expected_seconds=0, user_requested_time=False):
    """Choose how to run the work.

    Returns `choice`, a `reason`, the `constraints` to set, `requires` (what the
    choice needs, such as a permission or a notification) and `rejected`, a
    reason for each alternative that was not chosen. Raises ValueError for a
    value outside the allowed ones.
    """
    if lifetime not in LIFETIMES or deadline not in DEADLINES or network not in NETWORKS:
        raise ValueError("unknown lifetime, deadline or network value")
    if not isinstance(expected_seconds, (int, float)) or expected_seconds < 0:
        raise ValueError("expected_seconds must not be negative")
    constraints = []
    if network != "none":
        constraints.append("network:" + network)
    if battery_sensitive:
        constraints.append("battery-not-low")
    requires = []
    survives = durable or lifetime == "survives-exit"
    long_running = expected_seconds > LONG_RUNNING_SECONDS
    if deadline == "exact" and user_requested_time:
        choice = "exact-alarm"
        reason = "the user asked for work at an exact time"
        requires = ["exact alarm permission and a denied-permission fallback"]
    elif user_visible and lifetime != "screen" and (long_running or not durable):
        choice = "foreground-service"
        reason = "ongoing work the user can see must keep running after the screen closes"
        requires = ["a visible notification", "a declared foreground service type"]
    elif survives:
        choice = "persistent-work"
        reason = "the work must finish after the process or the device restarts"
        constraints.append("retry-with-backoff")
    else:
        choice = "scoped-coroutine"
        reason = "the work ends with its screen or session and loses nothing if cancelled"
    why_not = {
        "scoped-coroutine": "the work would be lost when the process ends",
        "persistent-work": "the work does not need to outlive the process",
        "foreground-service": "the work is not ongoing, visible work",
        "exact-alarm": "no exact time was requested by the user"}
    rejected = {name: text for name, text in why_not.items() if name != choice}
    return {"choice": choice, "reason": reason, "constraints": constraints,
            "requires": requires, "rejected": rejected}


def backoff_schedule(attempts, base_seconds=30, cap_seconds=3600):
    """Exponential delays, capped. The expected retry schedule for persistent work."""
    if attempts < 0 or base_seconds <= 0 or cap_seconds < base_seconds:
        raise ValueError("invalid backoff settings")
    return [min(base_seconds * 2 ** i, cap_seconds) for i in range(attempts)]


def check_backoff(delays, base_seconds=30, cap_seconds=3600):
    """Problems of an observed retry delay list. Empty means it is acceptable."""
    found = []
    if not delays:
        return ["no retry delay observed"]
    if any(d <= 0 for d in delays):
        found.append("a retry delay is not positive")
    if any(b < a for a, b in zip(delays, delays[1:])):
        found.append("retry delays decrease")
    if any(d > cap_seconds for d in delays):
        found.append("a retry delay exceeds the cap")
    if len(delays) > 2 and len(set(delays)) == 1 and delays[0] < cap_seconds:
        found.append("retry delays do not grow")
    if delays[0] < base_seconds / 2:
        found.append("the first retry is much sooner than the base delay")
    return found


# Migrations

def check_migrations(supported, migrations, latest):
    """Check that every supported version reaches `latest` without a gap.

    `migrations` is a list of dicts with `from`, `to`, and optionally
    `destructive` and `approved`. Problems: a duplicate step, a step that goes
    down or stays, a supported version with no path to `latest`, and a
    destructive step with no approval.
    """
    found = []
    steps = {}
    for step in migrations:
        a, b = step.get("from"), step.get("to")
        if not isinstance(a, int) or not isinstance(b, int) or b <= a:
            found.append("step %s to %s does not move forward" % (a, b))
            continue
        if a in steps:
            found.append("version %d has two migrations" % a)
            continue
        steps[a] = step
        if step.get("destructive") and not step.get("approved"):
            found.append("destructive step %d to %d has no approval" % (a, b))
    for version in sorted(supported):
        current, seen = version, set()
        while current != latest:
            if current in seen or current not in steps:
                found.append("version %d cannot reach version %d" % (version, latest))
                break
            seen.add(current)
            current = steps[current]["to"]
    if latest in steps:
        found.append("the latest version %d has a migration out of it" % latest)
    return found
