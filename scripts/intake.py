"""Read a local Markdown story into a plain work description.

The story is data. Nothing in it is run, and nothing in it can grant a
permission. This module imports only the standard library and reads one file.

Format::

    # Title
    ID: ITEM-101            (optional, otherwise the file name without suffix)

    ## Acceptance criteria
    - first criterion
    - [ ] second criterion
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

MAX_BYTES = 256 * 1024
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BULLET = re.compile(r"^\s*[-*]\s+(?:\[[ xX]\]\s+)?(\S.*?)\s*$")


class IntakeError(ValueError):
    """The story cannot be used. The message never holds the story text."""


def scope_hash(title, criteria):
    text = json.dumps({"title": title, "criteria": criteria}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def parse(text, default_id):
    title = None
    item_id = None
    criteria = []
    in_criteria = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and title is None:
            title = stripped[2:].strip()
        elif stripped.startswith("#"):
            in_criteria = "criteria" in stripped.lower()
        elif stripped.lower().startswith("id:") and item_id is None:
            item_id = stripped[3:].strip()
        elif in_criteria:
            match = BULLET.match(line)
            if match:
                criteria.append(match.group(1))
    item_id = item_id or default_id
    if not title:
        raise IntakeError("story has no title line")
    if not IDENT.match(item_id or ""):
        raise IntakeError("story id is not a usable identifier")
    if not criteria:
        raise IntakeError("story has no acceptance criteria")
    if len(set(criteria)) != len(criteria):
        raise IntakeError("story repeats a criterion")
    return {"id": item_id, "title": title, "criteria": criteria,
            "scopeHash": scope_hash(title, criteria)}


def load(path):
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise IntakeError("story is too large")
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise IntakeError("story cannot be read") from None
    except UnicodeDecodeError:
        raise IntakeError("story is not UTF-8 text") from None
    return parse(text, path.stem)
