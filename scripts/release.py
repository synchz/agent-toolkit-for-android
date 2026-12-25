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

`check_distribution` is the marketplace distribution readiness check. It
reads `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`,
checks that they are complete, that the version matches the one the command
line reports, that every asset path is relative and present and that no
optional pack leaks into the plugin, and then rehearses an offline install
from a local archive in a temporary directory. It makes no network call and
changes nothing in the toolkit tree.

`check_markdown_links` reads README.md, CONTRIBUTING.md and docs/**/*.md and
reports every relative link whose target file does not exist. It reads files
only and never contacts the network.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from validate_toolkit import is_link_or_junction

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
    ("marketplace-distribution", "plugin and marketplace manifests complete, version parity, "
                                 "relative assets present, no pack leakage, offline archive "
                                 "install"),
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


# Marketplace distribution readiness

PLUGIN_MANIFEST = ".claude-plugin/plugin.json"
MARKETPLACE_MANIFEST = ".claude-plugin/marketplace.json"
PACKS_DIR = "packs"
# Both patterns are used with fullmatch, so a trailing newline is refused.
PLUGIN_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Semantic Versioning 2.0.0: numeric parts and numeric prerelease identifiers
# have no leading zero, and no identifier is empty.
_NUMERIC = r"(?:0|[1-9][0-9]*)"
_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
VERSION = re.compile(r"{n}\.{n}\.{n}(?:-{p}(?:\.{p})*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
                     .format(n=_NUMERIC, p=_PRERELEASE_ID))
# The only marketplace source the offline archive reproduces: the plugin root.
PLUGIN_SOURCE = "./"
PLUGIN_REQUIRED = ("name", "version", "description", "license")
PLUGIN_PATH_KEYS = ("skills", "commands", "agents")
SKIPPED_PARTS = frozenset({"__pycache__", ".git"})
SKIPPED_SUFFIXES = (".pyc", ".pyo")
MAX_MANIFEST_BYTES = 1 << 20
# A fixed timestamp and mode make the rehearsal archive reproducible.
ARCHIVE_TIME = (1980, 1, 1, 0, 0, 0)
ARCHIVE_MODE = 0o100644 << 16
DISTRIBUTION_CHECKS = ("plugin-manifest", "marketplace-manifest", "version-parity",
                       "asset-paths", "pack-leakage", "offline-install")


class _Duplicate(ValueError):
    pass


def _strict_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise _Duplicate("duplicate key %r" % key)
        out[key] = value
    return out


def _refuse_constant(name):
    raise ValueError("non-standard JSON constant %s" % name)


def _load_json(root, path, where, found):
    """Strict JSON object at `path`, or None with a problem in `found`.

    The path is checked with `_unsafe_path` before anything is read.
    """
    unsafe = _unsafe_path(root, path)
    if unsafe:
        found.append("%s %s" % (where, unsafe))
        return None
    if not path.is_file():
        found.append("%s is missing or not a regular file" % where)
        return None
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            found.append("%s is too large" % where)
            return None
        data = json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=_strict_object, parse_constant=_refuse_constant)
    except _Duplicate as exc:
        found.append("%s has a %s" % (where, exc))
        return None
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        found.append("%s is not strict JSON" % where)
        return None
    if not isinstance(data, dict):
        found.append("%s must be a JSON object" % where)
        return None
    return data


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def _relative_problem(value):
    """Why `value` is not a './' path that stays inside the plugin, or None."""
    if not isinstance(value, str) or not value:
        return "is not a path string"
    if "\\" in value or "\x00" in value:
        return "contains a backslash or NUL"
    if not value.startswith("./"):
        return "must start with './'"
    if ".." in PurePosixPath(value).parts:
        return "must not contain a '..' segment"
    return None


def _resolves_inside(path, root):
    """Whether the real path of `path` lies inside the real path of `root`.

    None when either cannot be resolved, such as a symbolic link loop, which
    Python 3.12 and older raise as RuntimeError and newer versions as OSError.
    """
    try:
        real, top = path.resolve(), root.resolve()
    except (OSError, RuntimeError):
        return None
    try:
        real.relative_to(top)
    except ValueError:
        return False
    return True


def _unsafe_path(root, path):
    """Why `path` may not be read or walked as part of the plugin, or None.

    Every component from `root` down to `path`, the last one included, is
    looked at without following it and must not be a symbolic link or a
    Windows junction, so a linked `.claude`, `.claude-plugin` or nested
    directory is refused. Then the real path of `path` must lie inside the
    real path of `root`. Nothing is read.
    """
    root, path = Path(root), Path(path)
    try:
        relative = Path(os.path.relpath(os.path.normpath(str(path)), str(root)))
    except ValueError:
        return "is outside the toolkit"
    if relative.parts[:1] == ("..",):
        return "is outside the toolkit"
    current = root
    for part in relative.parts:
        if part == ".":
            continue
        current = current / part
        if is_link_or_junction(current):
            return "goes through the symbolic link %s" % current.relative_to(root).as_posix()
    real, top = os.path.realpath(str(path)), os.path.realpath(str(root))
    try:
        inside = os.path.commonpath([real, top]) == top
    except ValueError:  # different drives on Windows
        inside = False
    return None if inside else "resolves outside the toolkit"


def _plugin_problems(plugin):
    found = []
    for key in PLUGIN_REQUIRED:
        if not _nonblank(plugin.get(key)):
            found.append("plugin.json '%s' is required" % key)
    name = plugin.get("name")
    if _nonblank(name) and not PLUGIN_NAME.fullmatch(name):
        found.append("plugin.json 'name' must be lowercase letters, digits and single hyphens")
    author = plugin.get("author")
    if not isinstance(author, dict) or not _nonblank(author.get("name")):
        found.append("plugin.json 'author' must be an object with a nonblank 'name'")
    for key in ("homepage", "repository"):
        if key in plugin and not (isinstance(plugin[key], str)
                                  and plugin[key].startswith("https://")):
            found.append("plugin.json '%s' must start with 'https://'" % key)
    for key in PLUGIN_PATH_KEYS:
        if key not in plugin:
            found.append("plugin.json '%s' is required for distribution" % key)
    agents = plugin.get("agents")
    if "agents" in plugin and not (isinstance(agents, list) and agents):
        found.append("plugin.json 'agents' must be a nonempty list")
    return found


def _marketplace_problems(marketplace, plugin):
    """Completeness of the marketplace and its entry for this plugin."""
    found = []
    if not _nonblank(marketplace.get("name")):
        found.append("marketplace.json 'name' is required")
    owner = marketplace.get("owner")
    if not isinstance(owner, dict) or not _nonblank(owner.get("name")):
        found.append("marketplace.json 'owner' must be an object with a nonblank 'name'")
    entries = marketplace.get("plugins")
    if not isinstance(entries, list) or not entries:
        found.append("marketplace.json 'plugins' must be a nonempty list")
        return found, None
    matches, seen = [], {}
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            found.append("marketplace.json plugins/%d must be an object" % index)
            continue
        for key in ("name", "source"):
            if key not in item:
                found.append("marketplace.json plugins/%d '%s' is required" % (index, key))
        name = item.get("name")
        if isinstance(name, str):
            if name in seen:
                found.append("marketplace.json plugins/%d repeats the name %r of plugins/%d"
                             % (index, name, seen[name]))
            else:
                seen[name] = index
        if name == plugin.get("name"):
            matches.append(item)
    if not matches:
        found.append("marketplace.json lists no plugin named %r" % plugin.get("name"))
        return found, None
    if len(matches) > 1:
        found.append("marketplace.json lists the plugin %r %d times; exactly one entry "
                     "is required" % (plugin.get("name"), len(matches)))
        return found, None
    entry = matches[0]
    source = entry.get("source")
    if isinstance(source, str):
        problem = _relative_problem(source)
        if problem:
            found.append("marketplace.json source %s" % problem)
        elif PurePosixPath(source) != PurePosixPath(PLUGIN_SOURCE):
            found.append("marketplace.json source %s must be %r, the repository root: the "
                         "offline archive holds only the root plugin manifest"
                         % (source, PLUGIN_SOURCE))
    else:
        found.append("marketplace.json source must be a relative path for a local archive")
    return found, entry


def _version_problems(plugin, entry, expected_version):
    found = []
    version = plugin.get("version")
    if not (isinstance(version, str) and VERSION.fullmatch(version)):
        found.append("plugin.json 'version' is not a semantic version")
    if not _nonblank(expected_version) or expected_version == "unknown":
        found.append("the command line reports no toolkit version")
    elif version != expected_version:
        found.append("plugin.json version %r differs from the command line version %r"
                     % (version, expected_version))
    if entry is not None and "version" in entry and entry["version"] != version:
        found.append("marketplace.json version %r differs from plugin.json version %r"
                     % (entry.get("version"), version))
    return found


def _payload_files(directory):
    """Regular files below `directory`, sorted; links are reported, not followed."""
    files, links = [], []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).parts
        if SKIPPED_PARTS.intersection(relative) or path.name.endswith(SKIPPED_SUFFIXES):
            continue
        if is_link_or_junction(path):
            links.append(path)
        elif path.is_file():
            files.append(path)
    return files, links


def _asset_problems(root, plugin_root, plugin):
    """Problems of the manifest asset paths, the files they ship and the
    names of the shipped agents and skills."""
    found, shipped, names, agent_dirs = [], [], set(), set()
    agent_paths = plugin.get("agents") if isinstance(plugin.get("agents"), list) else []
    for key in ("skills", "commands"):
        if key not in plugin:
            continue  # reported by the plugin-manifest check
        value = plugin[key]
        problem = _relative_problem(value)
        if problem:
            found.append("plugin.json '%s' %s" % (key, problem))
            continue
        directory = plugin_root / value
        unsafe = _unsafe_path(root, directory)
        if unsafe:
            found.append("plugin.json '%s' %s %s" % (key, value, unsafe))
            continue
        if not directory.is_dir():
            found.append("plugin.json '%s' %s is not a directory inside the plugin" % (key, value))
            continue
        files, links = _payload_files(directory)
        found += ["%s is a symbolic link" % link.relative_to(root).as_posix() for link in links]
        if key == "skills":
            skills = [d for d in sorted(directory.iterdir()) if d.is_dir() and not d.is_symlink()]
            if not skills:
                found.append("plugin.json 'skills' %s holds no skill" % value)
            for skill in skills:
                if not (skill / "SKILL.md").is_file():
                    found.append("skill %s has no SKILL.md" % skill.relative_to(root).as_posix())
                else:
                    names.add(skill.name)
        elif not any(f.suffix == ".md" for f in files):
            found.append("plugin.json 'commands' %s holds no command" % value)
        shipped += files
    listed = set()
    for index, value in enumerate(agent_paths):
        problem = _relative_problem(value)
        if problem:
            found.append("plugin.json agents/%d %s" % (index, problem))
            continue
        if value in listed:
            found.append("plugin.json lists agent %s twice" % value)
            continue
        listed.add(value)
        path = plugin_root / value
        unsafe = _unsafe_path(root, path)
        if not value.endswith(".md"):
            found.append("plugin.json agent %s is not a .md file" % value)
        elif unsafe:
            found.append("plugin.json agent %s %s" % (value, unsafe))
        elif not path.is_file():
            found.append("plugin.json agent %s is missing" % value)
        else:
            shipped.append(path)
            names.add(path.stem)
            agent_dirs.add(path.parent)
    for directory in sorted(agent_dirs):
        if directory.is_dir():
            for path in sorted(directory.glob("*.md")):
                relative = "./" + path.relative_to(plugin_root).as_posix()
                if relative not in listed:
                    found.append("agent %s is not listed in plugin.json" % relative)
    return found, shipped, names


def _pack_problems(root, plugin_root, plugin, marketplace, shipped, shipped_names):
    """Pack paths or pack asset names that would reach the plugin.

    `shipped_names` holds the listed agent names and the skill directory
    names only; commands and other Markdown files are not compared.
    """
    found = []
    for where, document in (("plugin.json", plugin), ("marketplace.json", marketplace)):
        for path, value in _walk(document or {}):
            if isinstance(value, str) and re.search(r"(^|[./])%s(/|$)" % PACKS_DIR,
                                                    value.replace("\\", "/")):
                found.append("%s %s names the optional packs directory" % (where, path or "/"))
    packs = root / PACKS_DIR
    # The packs directory is checked before anything resolves a path against
    # it, so a linked or looping packs directory is refused, not followed.
    unsafe = _unsafe_path(root, packs)
    if unsafe:
        found.append("%s %s" % (PACKS_DIR, unsafe))
        return found
    for path in shipped:
        inside = _resolves_inside(path, packs)
        if inside is None:
            found.append("%s cannot be resolved" % path.relative_to(root).as_posix())
        elif inside:
            found.append("%s is a pack file in the plugin" % path.relative_to(root).as_posix())
    if not packs.is_dir():
        return found
    for pack in sorted(d for d in packs.iterdir() if d.is_dir() or is_link_or_junction(d)):
        unsafe = [(d, _unsafe_path(root, d)) for d in (pack, pack / "agents", pack / "skills")]
        unsafe = ["%s %s" % (d.relative_to(root).as_posix(), why) for d, why in unsafe if why]
        if unsafe:
            found += unsafe
            continue
        manifest = pack / "pack.json"
        if manifest.is_file() or is_link_or_junction(manifest):
            data = _load_json(root, manifest, "%s/%s/pack.json" % (PACKS_DIR, pack.name), found)
            if data is not None and data.get("default_enabled", False) is not False:
                found.append("pack %s is enabled by default" % pack.name)
        names = {p.stem for p in (pack / "agents").glob("*.md")}
        names |= {d.name for d in (pack / "skills").glob("*") if d.is_dir()}
        for name in sorted(names & shipped_names):
            found.append("pack %s asset %s is also shipped by the plugin" % (pack.name, name))
    return found


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_member(name):
    parts = PurePosixPath(name).parts
    return bool(parts) and not name.startswith("/") and ".." not in parts and "\\" not in name


def build_archive(plugin_root, files, destination):
    """Write a reproducible zip of `files` (paths below `plugin_root`).

    Members are sorted, stored uncompressed with a fixed timestamp and mode,
    so the same tree always gives the same archive. Returns its sha256.
    """
    members = sorted({p.relative_to(plugin_root).as_posix(): p for p in files}.items())
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_STORED) as archive:
        for name, path in members:
            info = zipfile.ZipInfo(name, ARCHIVE_TIME)
            info.external_attr = ARCHIVE_MODE
            archive.writestr(info, path.read_bytes())
    return _digest(destination)


def extract_archive(archive_path, destination):
    """Extract a local archive, refusing absolute, parent and link members."""
    found, names = [], []
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            mode = info.external_attr >> 16
            if not _safe_member(info.filename):
                found.append("archive member %r escapes the install directory" % info.filename)
            elif mode and (mode & 0o170000) == 0o120000:
                found.append("archive member %r is a symbolic link" % info.filename)
            elif not info.is_dir():
                names.append(info.filename)
        if found:
            return found, []
        for name in names:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    return found, names


def _install_problems(root, plugin_root, shipped, expected_version, rerun):
    """Archive the payload, install it in a temporary directory and recheck it."""
    found = []
    manifests = [root / PLUGIN_MANIFEST, root / MARKETPLACE_MANIFEST]
    payload = sorted(set(shipped) | set(manifests))
    unsafe = [(p, _unsafe_path(root, p)) for p in payload]
    unsafe = ["payload file %s %s" % (p.relative_to(root).as_posix(), why)
              for p, why in unsafe if why]
    if unsafe:
        return unsafe, {}
    with tempfile.TemporaryDirectory(prefix="aat-distribution-") as work:
        work = Path(work)
        archive = work / "plugin.zip"
        digest = build_archive(root, payload, archive)
        cache = work / "install"
        cache.mkdir()
        refused, names = extract_archive(archive, cache)
        if refused:
            return refused, {}
        for path in payload:
            relative = path.relative_to(root).as_posix()
            copy = cache / relative
            if not copy.is_file() or _digest(copy) != _digest(path):
                found.append("installed %s differs from the source" % relative)
        installed = rerun(cache, expected_version, install=False)
        for check in installed["checks"]:
            for problem in check["problems"]:
                found.append("after install: %s" % problem)
        info = {"archiveSha256": digest, "files": len(names),
                "bytes": sum(p.stat().st_size for p in payload)}
    return found, info


def check_distribution(root, expected_version, install=True):
    """Marketplace distribution readiness of the plugin at `root`.

    `expected_version` is the version the command line reports. Returns
    `ok`, one entry per check in DISTRIBUTION_CHECKS with its `problems`,
    and the archive facts when the offline install ran. No network call is
    made; the rehearsal works in a temporary directory that is removed.
    """
    root = Path(root)
    results = {name: [] for name in DISTRIBUTION_CHECKS}
    archive = {}
    plugin = _load_json(root, root / PLUGIN_MANIFEST, PLUGIN_MANIFEST,
                        results["plugin-manifest"])
    marketplace, entry = None, None
    plugin_root = root
    if plugin is not None:
        results["plugin-manifest"] += _plugin_problems(plugin)
        # The marketplace manifest is required, as the structural validator
        # requires it: a marketplace cannot offer the plugin without it.
        marketplace = _load_json(root, root / MARKETPLACE_MANIFEST, MARKETPLACE_MANIFEST,
                                 results["marketplace-manifest"])
        if marketplace is not None:
            problems, entry = _marketplace_problems(marketplace, plugin)
            # The source must be the repository root, so the plugin root is `root`.
            results["marketplace-manifest"] += problems
        results["version-parity"] += _version_problems(plugin, entry, expected_version)
        problems, shipped, names = _asset_problems(root, plugin_root, plugin)
        results["asset-paths"] += problems
        results["pack-leakage"] += _pack_problems(root, plugin_root, plugin, marketplace,
                                                  shipped, names)
        static_ok = not any(results[name] for name in DISTRIBUTION_CHECKS[:-1])
        if not install:
            results.pop("offline-install")
        elif static_ok:
            problems, archive = _install_problems(root, plugin_root, shipped, expected_version,
                                                  check_distribution)
            results["offline-install"] += problems
        else:
            results["offline-install"].append("not run: the manifest checks failed")
    else:
        for name in DISTRIBUTION_CHECKS[1:]:
            if name != "offline-install" or install:
                results[name].append("not run: plugin.json could not be read")
        if not install:
            results.pop("offline-install")
    checks = [{"id": name, "ok": not problems, "problems": problems}
              for name, problems in results.items()]
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "archive": archive,
            "network": False}


def distribution_gate(report):
    """The release readiness gate result for a `check_distribution` report."""
    failed = [c for c in report["checks"] if not c["ok"]]
    if not failed:
        return {"status": "pass",
                "detail": "%d check(s) passed; offline install of %d file(s), archive sha256 %s"
                          % (len(report["checks"]), report["archive"].get("files", 0),
                             report["archive"].get("archiveSha256", "none"))}
    first = failed[0]
    return {"status": "fail",
            "detail": "%d check(s) failed, first %s: %s"
                      % (len(failed), first["id"], first["problems"][0])}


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
