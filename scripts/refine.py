"""Turn a local story into a ready description, a size and a task graph.

Nothing here calls a model or a network. The functions check what a story
says and what a plan does, and report what is missing, so an ambiguous story
gets a decision request instead of a guess. They import only the standard
library and `contracts`, and read no file.

Story format (a Markdown text)::

    # Title
    ID: ITEM-101
    Component: <name>              (optional, used for sizing)
    Depends: ITEM-100, ITEM-099    (optional)

    ## Acceptance criteria
    - Given ..., when ..., then ...

    ## Tasks                       (optional)
    - T1 [C1,C2] paths: app/src/main/, app/src/test/ after: T0
"""

from __future__ import annotations

import posixpath
import re
import statistics

from contracts import task_paths

IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BULLET = re.compile(r"^\s*[-*]\s+(?:\[[ xX]\]\s+)?(\S.*?)\s*$")
TASK = re.compile(r"^(?P<id>[A-Za-z0-9][A-Za-z0-9._-]*)\s*\[(?P<criteria>[^\]]*)\]"
                  r"(?:\s+paths:\s*(?P<paths>.*?))?(?:\s+after:\s*(?P<after>.*))?$")
VAGUE = re.compile(
    r"\b(etc|and so on|tbd|tba|appropriate(?:ly)?|as needed|user[- ]friendly|"
    r"fast|quick(?:ly)?|nice|better|similar to|somehow|if possible|maybe|"
    r"should probably|and/or)\b|\?", re.IGNORECASE)
MIN_COMPARABLES = 3
SPLIT_ABOVE = 8


def parse_story(text):
    """Fields of a story. Missing parts stay empty; nothing is invented."""
    story = {"id": "", "title": "", "component": "", "depends": [],
             "criteria": [], "tasks": []}
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not story["title"]:
            story["title"] = stripped[2:].strip()
        elif stripped.startswith("#"):
            section = stripped.lstrip("#").strip().lower()
        elif section == "" and ":" in stripped:
            key, _, value = stripped.partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "id" and not story["id"]:
                story["id"] = value
            elif key == "component" and not story["component"]:
                story["component"] = value
            elif key == "depends":
                story["depends"] += [d.strip() for d in value.split(",") if d.strip()]
        elif "criteria" in section:
            match = BULLET.match(line)
            if match:
                story["criteria"].append(match.group(1))
        elif section.startswith("tasks"):
            match = BULLET.match(line)
            if match:
                story["tasks"].append(match.group(1))
    return story


def parse_task(line):
    """(task, problem). A task has id, criteria, allowedPaths and dependencies.

    `allowedPaths` is the TaskSpec field, so the task can go to the scheduler
    and the worker unchanged.
    """
    match = TASK.match(line)
    if not match:
        return None, "task line is not understood"
    split = lambda value: [v.strip() for v in (value or "").split(",") if v.strip()]  # noqa: E731
    return {"id": match.group("id"), "criteria": split(match.group("criteria")),
            "allowedPaths": split(match.group("paths")),
            "dependencies": split(match.group("after"))}, None


# Refinement

def ambiguities(text):
    """Vague words and question marks in one text, lowercased and sorted."""
    return sorted({m.group(0).lower() for m in VAGUE.finditer(text)})


def refine(story_text):
    """Check a story and say whether it is ready.

    `status` is `ready` or `needs_input`. When it needs input, `question` is one
    grouped question listing every open point, so the story waits on a single
    answer. Criteria get the ids C1, C2 and so on, in order.
    """
    story = parse_story(story_text)
    criteria = [{"id": "C%d" % (i + 1), "text": text, "vague": ambiguities(text)}
                for i, text in enumerate(story["criteria"])]
    problems = []
    if not story["title"]:
        problems.append("the story has no title")
    if story["id"] and not IDENT.match(story["id"]):
        problems.append("the story id is not a usable identifier")
    if not criteria:
        problems.append("the story has no acceptance criteria")
    if len({c["text"] for c in criteria}) != len(criteria):
        problems.append("the story repeats a criterion")
    points = []
    if story["title"] and ambiguities(story["title"]):
        points.append("title: unclear wording (%s)" % ", ".join(ambiguities(story["title"])))
    for c in criteria:
        if c["vague"]:
            points.append("%s: unclear wording (%s)" % (c["id"], ", ".join(c["vague"])))
    for dep in story["depends"]:
        if not IDENT.match(dep):
            problems.append("dependency %r is not a usable identifier" % dep)
    question = ""
    if points:
        question = ("Please decide each point with a concrete behaviour, so the "
                    "criteria can be tested: " + "; ".join(points) + ".")
    ready = not problems and not points
    return {"id": story["id"], "title": story["title"],
            "component": story["component"], "dependencies": story["depends"],
            "criteria": criteria, "problems": problems, "questions": points,
            "question": question, "status": "ready" if ready else "needs_input",
            "tasks": story["tasks"]}


# Sizing

def estimate(component, criteria_count, dependency_count, history):
    """A starting estimate from accepted stories of the same component.

    `history` is a list of dicts with `id`, `component` and `points`. With fewer
    than three comparables the result is provisional and has no number. Points
    are never converted to hours.
    """
    comparables = [h for h in history
                   if isinstance(h, dict) and h.get("component") == component
                   and isinstance(h.get("points"), (int, float))
                   and not isinstance(h.get("points"), bool) and h["points"] > 0]
    split = criteria_count > SPLIT_ABOVE
    result = {"estimate": None, "confidence": "provisional", "comparables": [],
              "splitSuggested": split,
              "note": "fewer than %d comparable stories; unestimated" % MIN_COMPARABLES}
    if len(comparables) < MIN_COMPARABLES:
        return result
    median = statistics.median(h["points"] for h in comparables)
    spread = max(h["points"] for h in comparables) - min(h["points"] for h in comparables)
    result.update(estimate=median, comparables=sorted(str(h.get("id")) for h in comparables),
                  confidence="low" if spread > median or dependency_count > 2 else "medium",
                  note="median of %d comparable stories" % len(comparables))
    return result


# Decision records

ADR_SECTIONS = ("Context", "Constraints", "Options", "Choice", "Consequences",
                "Verification", "Rollback", "Owner", "Revisit")


def adr_draft(title, context="", options=()):
    """A draft decision record with every required section present.

    The choice is left empty: a draft is not accepted until someone fills it in.
    """
    lines = ["# %s" % title, "", "Status: draft", ""]
    for name in ADR_SECTIONS:
        lines.append("## %s" % name)
        if name == "Context":
            lines.append(context)
        elif name == "Options":
            lines += ["- %s" % o for o in options]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def adr_problems(text):
    """What stops a decision record from being accepted."""
    found = []
    sections = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    for name in ADR_SECTIONS:
        if name not in sections:
            found.append("missing section %s" % name)
        elif not "".join(sections[name]).strip():
            found.append("empty section %s" % name)
    if "Status: accepted" not in text and "Status: draft" not in text:
        found.append("status is neither draft nor accepted")
    options = [l for l in sections.get("Options", []) if l.strip()]
    if "Status: accepted" in text and len(options) < 2:
        found.append("an accepted decision needs at least two options")
    return found


# Task graph

def _unsafe(path):
    if not path or path.startswith("/") or "\\" in path or re.match(r"^[A-Za-z]:", path):
        return True
    return ".." in path.split("/") or posixpath.normpath(path).startswith("..")


def _overlap(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def plan_tasks(story_text):
    """Tasks written in the story, and the problems found reading them."""
    refined = refine(story_text)
    tasks, problems = [], []
    for line in refined["tasks"]:
        task, problem = parse_task(line)
        if problem:
            problems.append("%s: %s" % (line.split()[0] if line.split() else "?", problem))
        else:
            tasks.append(task)
    return tasks, problems


def check_plan(criterion_ids, tasks):
    """Problems of a task graph, and its order of work.

    Returns `(problems, order)`. `order` is empty when the graph has a cycle
    or an unknown dependency. Two tasks that own overlapping paths must be
    ordered by a dependency; otherwise they could edit the same files at once.
    """
    problems = []
    by_id = {}
    normalized = []
    for task in tasks:
        if task["id"] in by_id:
            problems.append("duplicate task %s" % task["id"])
        try:
            paths = task_paths(task)
        except ValueError:
            problems.append("task %s gives allowedPaths and paths that differ" % task["id"])
            paths = []
        task = {k: v for k, v in task.items() if k != "paths"}
        task["allowedPaths"] = paths
        normalized.append(task)
        by_id[task["id"]] = task
    covered = set()
    for task in normalized:
        if not task["allowedPaths"]:
            problems.append("task %s owns no path" % task["id"])
        for path in task["allowedPaths"]:
            if _unsafe(path):
                problems.append("task %s has an unusable path %s" % (task["id"], path))
        for criterion in task["criteria"]:
            if criterion not in criterion_ids:
                problems.append("task %s names unknown criterion %s" % (task["id"], criterion))
            covered.add(criterion)
        for dep in task["dependencies"]:
            if dep not in by_id:
                problems.append("task %s depends on unknown task %s" % (task["id"], dep))
    for criterion in criterion_ids:
        if criterion not in covered:
            problems.append("criterion %s has no task" % criterion)
    order = _order(by_id, problems)
    if order:
        for i, first in enumerate(order):
            for second in order[i + 1:]:
                if _reaches(by_id, second, first):
                    continue
                for a in by_id[first]["allowedPaths"]:
                    for b in by_id[second]["allowedPaths"]:
                        if not _unsafe(a) and not _unsafe(b) and _overlap(a, b):
                            problems.append("tasks %s and %s both own %s without an order"
                                            % (first, second, a))
    return sorted(set(problems)), order if not problems else []


def _order(by_id, problems):
    waiting = {t: {d for d in task["dependencies"] if d in by_id}
               for t, task in by_id.items()}
    order = []
    while waiting:
        ready = sorted(t for t, deps in waiting.items() if not deps)
        if not ready:
            problems.append("dependency cycle among %s" % ", ".join(sorted(waiting)))
            return []
        for t in ready:
            order.append(t)
            del waiting[t]
        for deps in waiting.values():
            deps.difference_update(ready)
    return order


def _reaches(by_id, start, target, seen=None):
    """Whether `start` depends, directly or not, on `target`."""
    seen = seen if seen is not None else set()
    for dep in by_id[start]["dependencies"]:
        if dep == target:
            return True
        if dep in by_id and dep not in seen:
            seen.add(dep)
            if _reaches(by_id, dep, target, seen):
                return True
    return False
