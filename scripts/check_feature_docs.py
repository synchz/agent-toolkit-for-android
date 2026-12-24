"""Check that a pull request branch carries its feature document.

The convention is described in docs/features/README.md: every `feat/`,
`feature/` or `fix/` pull request adds or updates
`docs/features/<story-id>-<slug>.md`, and every feature document has the
seven sections in `SECTIONS`.

The check compares two git revisions with `git diff --name-only BASE...HEAD`,
the changes on HEAD since it left BASE, and reads file contents from HEAD,
not from the working tree. Usage:

    python scripts/check_feature_docs.py --base origin/beta --head HEAD \
        --branch feat/<slug>

Pass and fail:

- A feature doc is a Markdown file (`.md`) directly under `docs/features/`,
  other than the index `docs/features/README.md`. Files in subdirectories of
  `docs/features/` and files of other types are not feature docs.
- A branch whose name starts with `feat/`, `feature/` or `fix/`, in any
  case (for example `Feat/` or `FIX/`), fails unless at least one changed
  feature doc exists at HEAD. Other branches are not required to change a
  feature doc.
- On every branch, each changed feature doc that exists at HEAD must contain
  the seven section headings as Markdown headings (any level,
  case-insensitive). Fenced code blocks are ignored.

Exit codes: 0 when the check passes, 1 when it fails, 2 when it cannot run
(a revision that does not resolve, no merge base, git missing or failing).

Only the standard library is used. git runs without a shell, with read-only
commands only, isolated from the system and global git configuration, from
hooks and from inherited `GIT_*` variables.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

FEATURE_DIR = "docs/features/"
INDEX = FEATURE_DIR + "README.md"
GATED_PREFIXES = ("feat/", "feature/", "fix/")
SECTIONS = (
    "Requirement",
    "Use cases",
    "Acceptance criteria",
    "What was implemented",
    "Out of scope and known limits",
    "Tests and evidence",
    "Follow-ups",
)

PASS, FAIL, ERROR = 0, 1, 2

_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(```|~~~)")


GIT_CONFIG = ("-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
              "-c", "core.pager=cat", "-c", "gc.auto=0", "-c", "maintenance.auto=false")


class GitError(Exception):
    """A git command could not run or failed."""


def _git_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return env


def _git(root, *args):
    argv = ["git", *GIT_CONFIG, "-C", str(root), *args]
    try:
        done = subprocess.run(argv, shell=False, check=False, capture_output=True,
                              stdin=subprocess.DEVNULL, env=_git_env(), timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError("git %s could not run: %s" % (args[0], exc)) from exc
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()
        raise GitError("git %s failed (exit %d)%s" % (
            " ".join(args), done.returncode, ": " + detail if detail else ""))
    return done.stdout


def resolve(root, ref):
    """The commit `ref` names, or GitError when it does not resolve."""
    try:
        out = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options",
                   ref + "^{commit}")
    except GitError:
        raise GitError("cannot resolve %r to a commit. In CI, check out with "
                       "fetch-depth: 0 so the base branch is present; locally, "
                       "run git fetch first." % ref) from None
    return out.decode("ascii").strip()


def changed_paths(root, base, head):
    """Paths changed on `head` since it diverged from `base`."""
    out = _git(root, "diff", "--name-only", "--no-renames", "--no-ext-diff",
               "--no-textconv", "-z", "%s...%s" % (base, head), "--")
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def read_at(root, rev, path):
    """The text of `path` at `rev`, or None when it does not exist there."""
    try:
        kind = _git(root, "cat-file", "-t", "%s:%s" % (rev, path))
    except GitError:
        return None
    if kind.strip() != b"blob":
        return None
    return _git(root, "cat-file", "blob", "%s:%s" % (rev, path)).decode(
        "utf-8", "replace")


def _normalize(text):
    return " ".join(text.split()).casefold()


def headings(text):
    """The Markdown ATX headings of `text`, normalized, outside code fences."""
    found, fence = [], None
    for line in text.splitlines():
        match = _FENCE.match(line)
        if match:
            if fence is None:
                fence = match.group(1)
            elif match.group(1) == fence:
                fence = None
            continue
        if fence is None:
            heading = _HEADING.match(line)
            if heading:
                found.append(_normalize(heading.group(1)))
    return found


def missing_sections(text):
    """The required section titles that `text` has no heading for."""
    present = set(headings(text))
    return [s for s in SECTIONS if _normalize(s) not in present]


def is_gated(branch):
    """A branch that must change a feature doc: a gated prefix, in any case."""
    return branch.casefold().startswith(GATED_PREFIXES)


def is_feature_doc_path(path):
    """A feature doc: a Markdown file directly under docs/features/, not the index.

    Only these paths satisfy the gate, and every one of them is checked for
    the seven sections.
    """
    if not path.startswith(FEATURE_DIR) or path == INDEX:
        return False
    rest = path[len(FEATURE_DIR):]
    return "/" not in rest and rest.endswith(".md") and rest != ".md"


def _prefixes():
    return ", ".join(GATED_PREFIXES[:-1]) + " or " + GATED_PREFIXES[-1]


def check(root, base, head, branch):
    """Run the check. Returns (exit code, list of message lines)."""
    lines = []
    try:
        base_sha = resolve(root, base)
        head_sha = resolve(root, head)
        paths = changed_paths(root, base_sha, head_sha)
    except GitError as exc:
        return ERROR, ["ERROR: %s" % exc]

    lines.append("Comparing %s...%s (%s...%s), branch %r: %d changed path(s)." % (
        base, head, base_sha[:12], head_sha[:12], branch, len(paths)))
    failed = False

    candidates = [p for p in paths if is_feature_doc_path(p)]
    present = {p: read_at(root, head_sha, p) for p in candidates}
    present = {p: text for p, text in present.items() if text is not None}

    if is_gated(branch):
        if present:
            for path in sorted(present):
                lines.append("OK: feature doc changed: %s" % path)
        else:
            failed = True
            lines.append(
                "FAIL: branch %r starts with %s, but no feature doc (a .md "
                "file directly under %s other than %s) was added or changed "
                "(and still exists at %s). Add or update "
                "%s<story-id>-<slug>.md with the sections: %s." % (
                    branch, _prefixes(), FEATURE_DIR, INDEX,
                    head, FEATURE_DIR, ", ".join(SECTIONS)))
    else:
        lines.append("OK: branch %r does not start with %s; a feature doc is "
                     "not required." % (branch, _prefixes()))

    for path in sorted(present):
        missing = missing_sections(present[path])
        if missing:
            failed = True
            lines.append("FAIL: %s is missing section heading(s): %s" % (
                path, ", ".join(missing)))
        else:
            lines.append("OK: %s has all %d sections." % (path, len(SECTIONS)))

    lines.append("Feature docs check %s." % ("FAILED" if failed else "passed"))
    return (FAIL if failed else PASS), lines


def current_branch(root):
    try:
        name = _git(root, "rev-parse", "--abbrev-ref", "HEAD").decode(
            "utf-8", "replace").strip()
    except GitError:
        return None
    return None if name in ("", "HEAD") else name


def build_parser():
    parser = argparse.ArgumentParser(
        prog="check_feature_docs.py",
        description=(
            "Check the feature-documentation convention of docs/features/README.md "
            "for the changes in BASE...HEAD. A feat/, feature/ or fix/ branch "
            "(prefix in any case) must add or update a feature doc, a .md file "
            "directly under docs/features/ other than README.md, and every "
            "changed feature doc must contain the sections: %s." % (
                ", ".join(SECTIONS))),
        epilog="Exit codes: 0 pass, 1 fail, 2 the check could not run.")
    parser.add_argument("--base", required=True,
                        help="base revision, for example origin/beta")
    parser.add_argument("--head", default="HEAD",
                        help="head revision (default: HEAD)")
    parser.add_argument("--branch",
                        help="head branch name, for example feat/<slug> "
                             "(default: the branch checked out at --root)")
    parser.add_argument("--root", default=".",
                        help="git repository to inspect (default: the current "
                             "directory)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    branch = args.branch
    if branch is None:
        branch = current_branch(args.root)
        if branch is None:
            print("ERROR: no --branch given and HEAD is not on a branch; pass "
                  "--branch <head branch name>.", file=sys.stderr)
            return ERROR
    code, lines = check(args.root, args.base, args.head, branch)
    stream = sys.stderr if code == ERROR else sys.stdout
    for line in lines:
        print(line, file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
