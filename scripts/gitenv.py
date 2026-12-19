"""Run git isolated from the caller's configuration and environment.

Every git process the worker, the verifier and the review bundle start goes
through `run`, so none of them reads the system or global git configuration,
runs a hook of the repository it works on, or follows a `GIT_*` variable
inherited from the caller (such as `GIT_DIR`, `GIT_WORK_TREE` or
`GIT_INDEX_FILE`). Only the standard library is used.

What is not covered: the repository's own `.git/config` is still read (git
needs it), so a filter or diff driver named there and in `.gitattributes` can
still run. Diffs are taken with `--no-ext-diff` and `--no-textconv` by the
callers that print them.
"""

from __future__ import annotations

import os
import subprocess

# Options placed before the subcommand. `core.hooksPath` pointing at the null
# device means no hook is found; the others stop git from starting helpers.
CONFIG = ("-c", "core.hooksPath=" + os.devnull,
          "-c", "core.fsmonitor=false",
          "-c", "commit.gpgsign=false",
          "-c", "tag.gpgsign=false",
          "-c", "gc.auto=0",
          "-c", "maintenance.auto=false",
          "-c", "core.pager=cat")


def environment(identity=None, base=None):
    """A copy of `base` (default `os.environ`) with every `GIT_*` variable
    removed and the isolating ones set. `identity` adds author and committer
    variables, for a caller that commits."""
    source = os.environ if base is None else base
    env = {k: v for k, v in source.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    if identity:
        env.update(identity)
    return env


def argv(cwd, *args):
    """The command line for `git -C cwd args` with the isolating options."""
    return ["git"] + list(CONFIG) + ["-C", str(cwd)] + list(args)


def run(cwd, *args, identity=None, timeout=120, **kwargs):
    """subprocess.run for one isolated git command, without a shell.

    Standard input is closed unless `input` is given. Other keyword arguments
    go to subprocess.run unchanged.
    """
    if "input" not in kwargs:
        kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(argv(cwd, *args), shell=False, check=False,
                          env=environment(identity), timeout=timeout, **kwargs)
