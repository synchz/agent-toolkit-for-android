"""Check which scripts may import which.

Dependencies point inward. Workflow modules (records, run state, scheduling,
intake, evaluation, review, work sources) take plain data and return
decisions. They must not import Android modules, the command line wiring or a
provider SDK. Android modules may use the workflow layer. Only the wiring picks
concrete implementations and may import anything in this repository.

Every script outside the tests must be classified here, so a new file cannot
slip past the check. Names listed below that are not in the tree are skipped.
Only the standard library is used, and the check reads source text with `ast`;
it never imports the scripts.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

WORKFLOW = frozenset({
    "contracts", "runstore", "intake", "refine", "scheduler", "packets", "worker", "worksource",
    "mcpclient", "review", "evaluation", "gitenv", "evidencecheck", "runtime", "checkpoint",
    "perfcompare", "orchestration_patterns", "redaction", "security_audit", "clarification",
    "recorder", "exporter", "fast_path"})
ANDROID = frozenset({
    "discovery_build", "discovery_core", "discovery_environment", "discovery_indicators",
    "discovery_modules", "discovery_sources", "discovery_test_sources", "discovery_workspace",
    "inspect_project", "detect_project", "verifier", "devicematrix", "designcheck", "background",
    "syncscenarios", "release", "maintenance", "ui_pipeline", "specialist_workflows", "reliability",
    "eval_harness", "onboarding_benchmark", "init_project", "cli_shortcuts"})
WIRING = frozenset({"aat", "live_smoke", "devicerunner", "orchestrator", "vibe"})
TOOLKIT = frozenset({"validate_toolkit", "check_claude_code", "stdio_guard", "boundaries",
                     "inventory", "registry", "packs", "studio_config",
                     "check_feature_docs"})
CLASSES = {"workflow": WORKFLOW, "android": ANDROID, "wiring": WIRING, "toolkit": TOOLKIT}
DYNAMIC = ("importlib", "__import__")
STDLIB = frozenset(sys.stdlib_module_names)


def classify(name):
    for label, members in CLASSES.items():
        if name in members:
            return label
    return None


def imports_of(source):
    """Root module names imported anywhere in `source`, and whether it imports dynamically."""
    tree = ast.parse(source)
    roots, dynamic = set(), False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Name) and node.id == "__import__":
            dynamic = True
    if "importlib" in roots:
        dynamic = True
    return roots, dynamic


def check_module(name, source):
    """Problems for one module's source. Empty means it respects its layer."""
    label = classify(name)
    if label is None:
        return ["%s is not classified in boundaries.py" % name]
    try:
        roots, dynamic = imports_of(source)
    except SyntaxError:
        return ["%s cannot be parsed" % name]
    found = []
    local = WORKFLOW | ANDROID | WIRING | TOOLKIT
    for root in sorted(roots - {name}):
        if root in STDLIB:
            continue
        if root not in local:
            found.append("%s imports %s, which is neither the standard library nor a toolkit script"
                         % (name, root))
            continue
        target = classify(root)
        if label == "workflow" and target != "workflow":
            found.append("workflow module %s imports %s module %s" % (name, target, root))
        elif label == "android" and target in ("wiring",):
            found.append("android module %s imports wiring module %s" % (name, root))
        elif label == "toolkit" and target in ("workflow", "android", "wiring"):
            found.append("toolkit module %s imports %s module %s" % (name, target, root))
    if dynamic and label != "wiring":
        found.append("%s imports modules dynamically; only the wiring may" % name)
    return found


def check_tree(scripts_dir):
    """Check every non test script in a directory. Returns (problems, checked, skipped)."""
    scripts_dir = Path(scripts_dir)
    problems, checked = [], []
    for path in sorted(scripts_dir.glob("*.py")):
        if path.name.startswith("test_"):
            continue
        name = path.stem
        problems += check_module(name, path.read_text(encoding="utf-8"))
        checked.append(name)
    known = WORKFLOW | ANDROID | WIRING | TOOLKIT
    return problems, checked, sorted(known - set(checked))
