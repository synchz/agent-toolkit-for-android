"""Release plan checks, a staged rollout and a production watch.

The plan check makes sure one artifact is built once, bound to the checks that
passed for it, promoted unchanged from internal testing outward, signed by a
named service and free of secret material. The rollout moves one stage at a
time and only on a healthy report. The watch compares a release cohort with a
comparable earlier cohort and says `pending` when there is too little traffic.
Nothing here builds, signs, uploads or contacts a store. Only the standard
library is used.

`evaluate_release_readiness` combines the results of the automated gates
with the manual gates a person must complete. It never authorizes
publication: `autoPublish` is always False and `publishBlocked` always True,
and `refuse_publication` rejects every publication step (tag push, release
creation, package upload).

`check_markdown_links` reads README.md, CONTRIBUTING.md and docs/**/*.md and
reports every relative link whose target file does not exist. It reads files
only and never contacts the network.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote

SHA256 = re.compile(r"^[0-9a-f]{64}$")
STAGES = ("internal", "closed", "staged", "full")
IMPACTS = ("none", "additive", "destructive")
SECRET_KEYS = re.compile(r"(?i)(password|passphrase|private_?key|keystore(?!.*service)|secret|token)")
SECRET_VALUE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b[A-Za-z0-9+/_-]{40,}={0,2}\b")


def _walk(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, "%s/%s" % (path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(item, "%s/%d" % (path, index))
    else:
        yield path, value


def secret_problems(plan):
    """Paths in a plan that look like secret material. The values are never returned."""
    found = []
    for path, value in _walk(plan):
        key = path.rsplit("/", 1)[-1]
        sha_field = key.lower().endswith("sha256") or key.lower() == "revision"
        if SECRET_KEYS.search(key) and value not in (None, ""):
            found.append("%s: a secret field is present" % path)
        elif isinstance(value, str) and SECRET_VALUE.search(value) and not sha_field:
            found.append("%s: the value looks like secret material" % path)
    return found


def check_release_plan(plan, previous_version_code, required_checks):
    """Problems that stop a release plan. Empty means the plan may start.

    `required_checks` are the check ids that must have passed for the artifact.
    """
    found = []
    code = plan.get("versionCode")
    if not isinstance(code, int) or isinstance(code, bool) or code <= previous_version_code:
        found.append("versionCode must be an integer above %d" % previous_version_code)
    for field in ("versionName", "changelog"):
        if not str(plan.get(field, "")).strip():
            found.append("%s is required" % field)
    artifact = plan.get("artifact") or {}
    digest = artifact.get("sha256")
    if not (isinstance(digest, str) and SHA256.match(digest)):
        found.append("the artifact needs a sha256 digest")
    revision = plan.get("revision")
    by_id = {c.get("id"): c for c in plan.get("checks", [])}
    for check_id in required_checks:
        check = by_id.get(check_id)
        if check is None:
            found.append("required check %s is missing" % check_id)
        elif check.get("verdict") != "passed":
            found.append("required check %s did not pass" % check_id)
        elif check.get("revision") != revision or check.get("artifactSha256") != digest:
            found.append("required check %s is not bound to this revision and artifact" % check_id)
    stages = plan.get("stages") or []
    if not stages or stages[0].get("name") != "internal":
        found.append("the first stage must be internal testing")
    names = [s.get("name") for s in stages]
    if any(n not in STAGES for n in names) or names != sorted(set(names), key=STAGES.index):
        found.append("stages must be unique and in order: " + ", ".join(STAGES))
    for stage in stages:
        if stage.get("artifactSha256") != digest:
            found.append("stage %s does not use the planned artifact" % stage.get("name"))
    signing = plan.get("signing") or {}
    if not str(signing.get("service", "")).strip():
        found.append("signing must name a signing service")
    impact = plan.get("migrationImpact")
    if impact not in IMPACTS:
        found.append("migrationImpact must be one of " + ", ".join(IMPACTS))
    elif impact == "destructive" and not plan.get("approval"):
        found.append("a destructive migration needs a recorded approval")
    watch = plan.get("watch") or {}
    if not str(watch.get("owner", "")).strip():
        found.append("the watch needs an owner")
    for key in ("windowHours", "minSessions"):
        if not isinstance(watch.get(key), int) or isinstance(watch.get(key), bool) or watch.get(key) < 1:
            found.append("watch %s must be a positive integer" % key)
    if not watch.get("stopConditions"):
        found.append("the watch needs stop conditions")
    return found + secret_problems(plan)


# Production watch

DEFAULT_RULES = {"crashFreeDropPoints": 0.5, "anrRiseCount": 0.1, "startupWorsePct": 15.0}


def compare_cohorts(baseline, current, min_sessions=1000, rules=DEFAULT_RULES):
    """Compare a release cohort with a comparable earlier one.

    Cohorts have `sessions`, `crashFreePct`, `anrRatePct` and `startupP50Ms`.
    Fewer sessions than `min_sessions` in either gives `pending`. Otherwise the
    result is `ok` or `regression`, with the reasons.
    """
    for cohort in (baseline, current):
        if not isinstance(cohort.get("sessions"), int) or cohort["sessions"] < min_sessions:
            return {"status": "pending", "reasons": ["fewer than %d sessions" % min_sessions]}
    reasons = []
    if baseline["crashFreePct"] - current["crashFreePct"] > rules["crashFreeDropPoints"]:
        reasons.append("crash free sessions dropped from %.2f%% to %.2f%%"
                       % (baseline["crashFreePct"], current["crashFreePct"]))
    if current["anrRatePct"] - baseline["anrRatePct"] > rules["anrRiseCount"]:
        reasons.append("ANR rate rose from %.2f%% to %.2f%%"
                       % (baseline["anrRatePct"], current["anrRatePct"]))
    if baseline["startupP50Ms"] > 0 and (current["startupP50Ms"] - baseline["startupP50Ms"]) \
            / baseline["startupP50Ms"] * 100 > rules["startupWorsePct"]:
        reasons.append("median startup is slower than the baseline")
    return {"status": "regression" if reasons else "ok", "reasons": reasons}


def respond(report, may_pause=False, flag_available=False):
    """Actions for a watch report. Halting a rollout does not remove installed versions."""
    if report["status"] == "pending":
        return {"actions": ["keep-observing"], "notes": ["too little traffic to decide"]}
    if report["status"] == "ok":
        return {"actions": ["continue"], "notes": []}
    actions = ["pause-expansion"] if may_pause else ["ask-owner-to-pause"]
    if flag_available:
        actions.append("disable-feature-flag")
    actions += ["collect-sanitized-reproduction", "create-hotfix"]
    return {"actions": actions,
            "notes": ["installed versions stay installed", "plan a forward fix compatible with migrated data"]}


class Rollout:
    """One stage at a time. A stage advances only on an `ok` report."""

    def __init__(self, plan):
        self.stages = [s["name"] for s in plan["stages"]]
        self.index = 0
        self.paused = False
        self.log = [("start", self.stages[0])]

    @property
    def stage(self):
        return self.stages[self.index]

    def observe(self, report, may_pause=True, flag_available=False):
        """Feed one watch report. Returns the response actions."""
        response = respond(report, may_pause, flag_available)
        if report["status"] == "regression":
            self.paused = True
            self.log.append(("paused", self.stage))
        return response

    def advance(self, report):
        if self.paused:
            raise ValueError("the rollout is paused")
        if report["status"] != "ok":
            raise ValueError("the stage is not healthy yet")
        if self.index + 1 >= len(self.stages):
            raise ValueError("already at the last stage")
        self.index += 1
        self.log.append(("advanced", self.stage))
        return self.stage

    def resume(self, fixed_artifact_sha256, plan_sha256):
        """Resume only with a different artifact: a forward fix, not the same build."""
        if not self.paused:
            raise ValueError("the rollout is not paused")
        if fixed_artifact_sha256 == plan_sha256:
            raise ValueError("resume needs a new artifact, not the paused one")
        self.paused = False
        self.log.append(("resumed", self.stage))


def rehearse(plan, reports, may_pause=True, flag_available=False):
    """Drive a rollout with a list of watch reports, one per stage.

    Advances on `ok`, stops and pauses on a regression, waits on `pending`.
    Returns the log, the final stage and the actions of the last report.
    """
    rollout = Rollout(plan)
    last = {"actions": [], "notes": []}
    for report in reports:
        last = rollout.observe(report, may_pause, flag_available)
        if rollout.paused:
            break
        if report["status"] == "ok" and rollout.index + 1 < len(rollout.stages):
            rollout.advance(report)
    return {"log": rollout.log, "stage": rollout.stage, "paused": rollout.paused,
            "lastActions": last["actions"], "notes": last["notes"]}


# Release readiness

AUTOMATED_GATES = (
    ("validator", "structural validator: 0 errors, 0 warnings"),
    ("boundaries", "import boundaries of scripts/ respected"),
    ("security-audit", "permission manifest, SBOM, secret scan, privacy, read-only defaults"),
    ("reliability-drills", "process death, interrupted builds, corrupt checkpoints, permission "
                           "denial, install, upgrade and rollback with zero false passes"),
    ("evaluation", "13-dimension evaluation harness run locally"),
    ("docs-links", "relative Markdown links in README.md, CONTRIBUTING.md and docs/ resolve"),
)
MANUAL_GATES = (
    ("physical-device-verification", "run the release candidate on real Android hardware and "
                                     "record the device, build and result"),
    ("branch-protection", "confirm branch protection and required checks on the target release "
                          "branches in the repository settings"),
    ("signing", "sign the release tag and artifacts with the owner's key; no key is in this "
                "repository or available to automation"),
    ("owner-approval", "the repository owner approves the release in writing"),
)
PUBLICATION_STEPS = ("git-tag-push", "github-release-create", "package-upload",
                     "store-upload", "marketplace-publish")
GATE_STATUSES = ("pass", "fail", "not-run")


def evaluate_release_readiness(results):
    """Readiness from automated gate results. Never authorizes publication.

    `results` maps an automated gate id to `{"status": "pass"|"fail"|"not-run",
    "detail": text}`. A gate that is missing or has another status counts as
    not run. Manual gates are always `pending-human`: no automated evidence can
    complete them. Returns `automatedReady` (every automated gate passed),
    `releaseReady` (always False while a manual gate is pending), the gates,
    `autoPublish` False, `publishBlocked` True and the stop point.
    """
    automated = []
    for gate_id, title in AUTOMATED_GATES:
        result = results.get(gate_id) if isinstance(results, dict) else None
        status = result.get("status") if isinstance(result, dict) else None
        if status not in GATE_STATUSES:
            status = "not-run"
        automated.append({"id": gate_id, "title": title, "status": status,
                          "detail": str(result.get("detail", "")) if isinstance(result, dict)
                          else "no result"})
    manual = [{"id": gate_id, "title": title, "status": "pending-human"}
              for gate_id, title in MANUAL_GATES]
    automated_ready = all(g["status"] == "pass" for g in automated)
    failing = [g["id"] for g in automated if g["status"] != "pass"]
    return {
        "automatedReady": automated_ready,
        "releaseReady": False,
        "automatedGates": automated,
        "manualGates": manual,
        "blockers": failing + [g["id"] for g in manual],
        "autoPublish": False,
        "publishBlocked": True,
        "stoppedBefore": list(PUBLICATION_STEPS),
        "nextStep": ("complete the manual gates; a person publishes the release"
                     if automated_ready else "fix the failing automated gates: "
                     + ", ".join(failing)),
    }


def refuse_publication(step):
    """Every publication step is refused here. Raises ValueError, always."""
    raise ValueError("publication step %s is not performed by the toolkit; a person "
                     "publishes after the manual gates" % (step if step in PUBLICATION_STEPS
                                                          else "unknown"))


# Markdown link consistency

LINK_SOURCES = ("README.md", "CONTRIBUTING.md")
LINK_SOURCE_DIRS = ("docs",)
# A fence line: indentation, the fence run and the rest of the line. A backtick
# fence's info string may not hold a backtick; such a line is inline code.
FENCE = re.compile(r"^( *)(`{3,}(?=[^`]*$)|~{3,})(.*)$")
LIST_ITEM = re.compile(r"^( *)([-+*]|\d{1,9}[.)])( +|$)")
PARAGRAPH = re.compile(r"(?:[^\n]*\S[^\n]*(?:\n|$))+")
BACKTICKS = re.compile(r"`+")
_DESTINATION = (r"(<(?:\\.|[^<>\n\\])*>"
                r"|(?:\\.|[^\s()\\]|\((?:\\.|[^\s()\\])*\))*)")
_TITLE = r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)))?"""
# An inline link or image: the destination may start on the next line, and the
# closing parenthesis, after an optional title, is required.
INLINE_LINK = re.compile(r"!?\[(?:\\.|[^\[\]\\]|\[(?:\\.|[^\[\]\\])*\])*\]\(\s*"
                         + _DESTINATION + _TITLE + r"\s*\)")
# A reference definition: the destination may be on the line after the label.
REFERENCE_DEF = re.compile(r"^ {0,3}\[(?:\\.|[^\[\]\\])+\]:[ \t]*(?:\n[ \t]*)?"
                           r"(<(?:\\.|[^<>\n\\])*>|\S+)", re.MULTILINE)
BACKSLASH_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _link_source_scan(root):
    """`(files, problems)`: the Markdown files whose links are checked, and source problems.

    A source directory, or a directory inside one, that is a symbolic link is
    never listed or followed. It is reported as a problem instead, so a link
    to a directory outside the repository cannot be read and cannot hide
    files from the check.
    """
    root = Path(root)
    found = [root / name for name in LINK_SOURCES if (root / name).is_file()]
    problems, pending = [], []

    def linked_directory(path):
        relative = path.relative_to(root).as_posix()
        try:
            outside = not _inside(root.resolve(), path.resolve())
        except (OSError, RuntimeError, ValueError):
            outside = True
        reason = ("source directory is outside the repository" if outside
                  else "source directory is a symbolic link and is not followed")
        problems.append({"file": relative, "line": 0, "target": "", "reason": reason})

    for directory in LINK_SOURCE_DIRS:
        base = root / directory
        if base.is_symlink():
            if base.is_dir():
                linked_directory(base)
        elif base.is_dir():
            pending.append(base)
    docs = []
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                if entry.is_symlink():
                    # Path.is_dir and is_file report a link loop as False.
                    if path.is_dir():
                        linked_directory(path)
                    elif entry.name.endswith(".md") and path.is_file():
                        docs.append(path)
                elif entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                elif entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
                    docs.append(path)
    problems.sort(key=lambda p: p["file"])
    return found + sorted(docs), problems


def markdown_link_sources(root):
    """The Markdown files whose links are checked, sorted, as paths under `root`.

    A file name may be a symbolic link; `check_markdown_links` resolves each
    one and reads it only when its real path is inside `root`. A directory
    that is a symbolic link is never listed.
    """
    return _link_source_scan(root)[0]


def _without_fenced_code(text):
    """`text` with every line of a fenced code block emptied; lines keep their numbers.

    A fence opens with up to three spaces of indentation, or up to three
    spaces beyond the content indentation of an enclosing list item. It closes
    with a run of the same character, at least as long, followed only by
    whitespace. A fence inside a list item also ends at the first nonblank
    line indented less than that item's content, which is then read as text.
    """
    lines = text.split("\n")
    items, fence = [], None
    for index, raw in enumerate(lines):
        line = raw.expandtabs(4)
        found = FENCE.match(line)
        indent = len(line) - len(line.lstrip(" "))
        if fence is not None:
            run, base = fence
            if line.strip() and indent < base:
                # The line leaves the list item that holds the fence, which
                # ends the block; the line itself is read as ordinary text.
                fence = None
            else:
                if (found and found.group(2)[0] == run[0] and len(found.group(2)) >= len(run)
                        and not found.group(3).strip() and len(found.group(1)) <= base + 3):
                    fence = None
                lines[index] = ""
                continue
        if not line.strip():
            continue
        item = LIST_ITEM.match(line)
        while items and indent < items[-1]:
            items.pop()
        if item:
            items.append(len(item.group(1)) + len(item.group(2)) + max(len(item.group(3)), 1))
            continue
        if found:
            base = next((c for c in reversed([0] + items) if c <= indent <= c + 3), None)
            if base is not None:
                fence = (found.group(2), base)
                lines[index] = ""
    return "\n".join(lines)


def _inline_links(paragraph):
    """`(offset, target)` of each inline link in `paragraph` that is not inside a code span."""
    found, pos = [], 0
    while pos < len(paragraph):
        link = INLINE_LINK.search(paragraph, pos)
        tick = BACKTICKS.search(paragraph, pos)
        if tick and (link is None or tick.start() < link.start()):
            run = tick.group(0)
            close = re.compile(r"(?<!`)" + run + r"(?!`)").search(paragraph, tick.end())
            pos = close.end() if close else tick.end()
            continue
        if link is None:
            break
        found.append((link.start(), link.group(1)))
        pos = link.end()
    return found


def _code_spans(paragraph):
    """`(start, end)` of each code span in `paragraph`, ignoring those inside link destinations."""
    spans, pos = [], 0
    while pos < len(paragraph):
        link = INLINE_LINK.search(paragraph, pos)
        tick = BACKTICKS.search(paragraph, pos)
        if tick is None:
            break
        if link and link.start() < tick.start():
            pos = link.end()
            continue
        close = re.compile(r"(?<!`)" + tick.group(0) + r"(?!`)").search(paragraph, tick.end())
        if close:
            spans.append((tick.start(), close.end()))
            pos = close.end()
        else:
            pos = tick.end()
    return spans


def markdown_links(text):
    """`(line, target)` for each inline link, image and reference definition.

    Fenced code blocks, including fences indented inside list items, and
    links inside code spans are skipped, so commands and examples are not
    read as links. A destination may start on the line after the link text or
    label; the line reported is the one where the link starts.
    """
    text = _without_fenced_code(text)
    links = []
    for block in PARAGRAPH.finditer(text):
        paragraph, start = block.group(0), block.start()
        targets = _inline_links(paragraph)
        spans = _code_spans(paragraph)
        for definition in REFERENCE_DEF.finditer(paragraph):
            if not any(a <= definition.start() < b for a, b in spans):
                targets.append((definition.start(), definition.group(1)))
        for offset, target in sorted(targets):
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            if target:
                links.append((text.count("\n", 0, start + offset) + 1, target))
    return links


def _local_path(target):
    """The file part of a relative link target, or None for an external or anchor link.

    Backslash escapes and percent-encoding are decoded, in that order.
    """
    if SCHEME.match(target) or target.startswith(("#", "//")):
        return None
    path = re.split(r"[#?]", target, maxsplit=1)[0]
    return unquote(BACKSLASH_ESCAPE.sub(r"\1", path)) if path else None


def _inside(root, path):
    return path == root or root in path.parents


def check_markdown_links(root):
    """Broken relative links in the toolkit's Markdown files.

    Returns `{"ok", "files", "links", "problems"}`. Each problem names the
    source file relative to `root`, the line, the target and the reason. A
    target outside `root` is a problem as well, because consumers and readers
    of the repository cannot follow it. A source whose real path is outside
    `root`, through a symbolic link, is reported and never read. A source
    directory that is a symbolic link, or a symbolic link to a directory
    inside one, is reported and never listed. A target that cannot be
    resolved, such as a link loop or a path holding a NUL byte, is a problem.
    Only files are read.
    """
    root = Path(root).resolve()
    files, problems = _link_source_scan(root)
    checked = 0
    for source in files:
        relative = source.relative_to(root).as_posix()
        real = source.resolve()
        if not _inside(root, real):
            problems.append({"file": relative, "line": 0, "target": "",
                             "reason": "source is outside the repository"})
            continue
        try:
            text = real.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            problems.append({"file": relative, "line": 0, "target": "",
                             "reason": "file cannot be read as UTF-8"})
            continue
        for number, target in markdown_links(text):
            path = _local_path(target)
            if path is None:
                continue
            checked += 1
            base = root if path.startswith("/") else source.parent
            try:
                resolved = (base / path.lstrip("/")).resolve()
                if not _inside(root, resolved):
                    reason = "target is outside the repository"
                elif not resolved.exists():
                    reason = "target does not exist"
                else:
                    continue
            except (OSError, RuntimeError, ValueError):
                # A symbolic link loop or a NUL byte in the decoded path.
                reason = "target path cannot be resolved"
            problems.append({"file": relative, "line": number, "target": target,
                             "reason": reason})
    return {"ok": not problems, "files": len(files), "links": checked, "problems": problems}
