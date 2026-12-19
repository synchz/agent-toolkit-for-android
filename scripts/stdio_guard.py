"""Shared standard output failure handling for the command line entry points.

drop_unwritable_stdout() is called after a failed flush of standard output,
for example into a closed pipe. Without it the interpreter flushes again at
exit, prints a second message and replaces the intended exit code with 120.
Used by aat.py and inspect_project.py; it imports neither of them.

Standard library only.
"""

import os
import sys


def drop_unwritable_stdout():
    """After a failed flush, point standard output at the null device so the
    flush at interpreter exit cannot fail again. Only the real standard
    output is touched; a stream a caller substituted is left alone."""
    if sys.stdout is not sys.__stdout__:
        return
    try:
        sys.stdout.flush()
    except (OSError, ValueError):
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, sys.stdout.fileno())
            os.close(null)
        except (OSError, ValueError):
            pass
