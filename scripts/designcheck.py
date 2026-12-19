"""Design catalog, visual input and screenshot review checks.

These checks work on plain data: a design catalog, a list of UI elements read
from a design or an image, layout dumps taken from a render, sampled animation
values and PNG files. They do not render anything and need no device. Only the
standard library is used.

An implementing worker may not approve its own change to a reference image;
`check_golden_change` enforces that.
"""

from __future__ import annotations

import re
import struct
import zlib

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
REQUIRED_STATES = ("loading", "empty", "success", "error", "offline")
GEOMETRY = ("x", "y", "w", "h")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 25_000_000


# Catalog

def check_catalog(catalog):
    """Shape and duplicate problems of a design catalog."""
    found = []
    if not isinstance(catalog, dict):
        return ["catalog is not an object"]
    colors = catalog.get("colors", {})
    for name, value in sorted(colors.items()):
        if not isinstance(value, str) or not HEX.match(value):
            found.append("color %s is not a #rrggbb value" % name)
    for group in ("colors", "spacing", "shapes"):
        seen = {}
        for name, value in sorted(catalog.get(group, {}).items()):
            key = value.lower() if isinstance(value, str) else value
            if key in seen:
                found.append("duplicate %s value: %s and %s" % (group, seen[key], name))
            seen.setdefault(key, name)
    for name, value in sorted(catalog.get("spacing", {}).items()):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            found.append("spacing %s is not a non-negative number" % name)
    for name, style in sorted(catalog.get("typography", {}).items()):
        if not (isinstance(style, dict) and isinstance(style.get("size"), (int, float))
                and isinstance(style.get("weight"), int)):
            found.append("typography %s needs size and weight" % name)
    for name, motion in sorted(catalog.get("motion", {}).items()):
        duration = motion.get("durationMs") if isinstance(motion, dict) else None
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            found.append("motion %s needs a non-negative durationMs" % name)
        if not isinstance(motion, dict) or not motion.get("easing"):
            found.append("motion %s needs an easing" % name)
    for name, component in sorted(catalog.get("components", {}).items()):
        if not isinstance(component, dict) or not isinstance(component.get("variants"), list):
            found.append("component %s needs a variants list" % name)
    return found


def _token_for(catalog, group, value):
    for name, candidate in sorted(catalog.get(group, {}).items()):
        if str(candidate).lower() == str(value).lower():
            return name
    return None


# Visual input

def resolve(elements, catalog):
    """Trace each design element to the catalog.

    Each element has `id`, `component`, optional `variant`, `props` (a color or
    a spacing value, literal or `token:<name>`), optional `inferred` and an
    optional documented `exception`. The result per element is one of `exact`,
    `variant` (the component exists, the variant does not), `new` (no such
    component) or `exception`. Literal values that equal a token are reported
    so the token is used, and literals that match none are reported as open.
    """
    components = catalog.get("components", {})
    traced, problems = [], []
    for element in elements:
        entry = {"id": element.get("id"), "result": "", "useTokens": [], "openLiterals": [],
                 "inferred": bool(element.get("inferred"))}
        name, variant = element.get("component"), element.get("variant")
        if element.get("exception"):
            entry["result"] = "exception"
        elif name in components:
            entry["result"] = "exact" if variant is None or variant in components[name]["variants"] \
                else "variant"
        else:
            entry["result"] = "new"
        for prop, value in sorted((element.get("props") or {}).items()):
            if isinstance(value, str) and value.startswith("token:"):
                group = "colors" if "color" in prop.lower() else "spacing"
                if value[6:] not in catalog.get(group, {}):
                    problems.append("%s: unknown token %s" % (element.get("id"), value[6:]))
                continue
            group = "colors" if isinstance(value, str) and value.startswith("#") else "spacing"
            token = _token_for(catalog, group, value)
            if token:
                entry["useTokens"].append({"prop": prop, "token": token})
            else:
                entry["openLiterals"].append(prop)
        traced.append(entry)
    return {"elements": traced, "problems": problems,
            "needsDecision": [e["id"] for e in traced
                              if e["result"] in ("variant", "new") or e["openLiterals"]]}


def missing_states(states_covered):
    """Required screen states the design does not show."""
    return [s for s in REQUIRED_STATES if s not in set(states_covered)]


# Layout comparison

def compare_layouts(reference, actual, geometry_tolerance=1.0, gap_tolerance=1.0):
    """Differences between two layout dumps (lists of elements by `id`).

    Compared: geometry, text size, color token, and the vertical and horizontal
    gaps between consecutive siblings (spacing regressions).
    """
    ref = {e["id"]: e for e in reference}
    act = {e["id"]: e for e in actual}
    diffs = []
    for id_ in sorted(set(ref) - set(act)):
        diffs.append({"id": id_, "kind": "missing"})
    for id_ in sorted(set(act) - set(ref)):
        diffs.append({"id": id_, "kind": "unexpected"})
    for id_ in sorted(set(ref) & set(act)):
        for key in GEOMETRY:
            if abs(ref[id_].get(key, 0) - act[id_].get(key, 0)) > geometry_tolerance:
                diffs.append({"id": id_, "kind": "geometry", "property": key})
        for key in ("textSize", "colorToken"):
            if ref[id_].get(key) != act[id_].get(key):
                diffs.append({"id": id_, "kind": "style", "property": key})
    order = [e["id"] for e in reference if e["id"] in act]
    for first, second in zip(order, order[1:]):
        for axis, start, size in (("vertical", "y", "h"), ("horizontal", "x", "w")):
            before = ref[second][start] - (ref[first][start] + ref[first][size])
            after = act[second][start] - (act[first][start] + act[first][size])
            if abs(before - after) > gap_tolerance:
                diffs.append({"id": second, "kind": "spacing", "property": axis,
                              "expected": before, "actual": after})
    return diffs


# Images

def read_png(data):
    """(width, height, channels, rows) of an 8 bit, non interlaced RGB or RGBA PNG."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    pos, header, idat = 8, None, b""
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("no header")
    width, height, depth, color, _, _, interlace = header
    if depth != 8 or color not in (2, 6) or interlace != 0:
        raise ValueError("unsupported PNG")
    if width * height > MAX_PIXELS:
        raise ValueError("image too large")
    channels = 3 if color == 2 else 4
    stride = width * channels
    raw = zlib.decompress(idat)
    if len(raw) != height * (stride + 1):
        raise ValueError("bad image data")
    rows, previous = [], bytearray(stride)
    for y in range(height):
        offset = y * (stride + 1)
        kind, line = raw[offset], bytearray(raw[offset + 1:offset + 1 + stride])
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = previous[i]
            upleft = previous[i - channels] if i >= channels else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                p = left + up - upleft
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - upleft)
                pred = left if pa <= pb and pa <= pc else up if pb <= pc else upleft
                line[i] = (line[i] + pred) & 255
            elif kind != 0:
                raise ValueError("bad filter")
        rows.append(line)
        previous = line
    return width, height, channels, rows


def image_diff(reference, actual, masks=(), channel_tolerance=0, max_ratio=0.0):
    """Compare two PNG files (bytes), ignoring `masks` rectangles (x, y, w, h).

    Returns `same`, the share of differing pixels, and the bounding box of the
    differences. A size mismatch is never the same.
    """
    wa, ha, ca, ra = read_png(reference)
    wb, hb, cb, rb = read_png(actual)
    if (wa, ha, ca) != (wb, hb, cb):
        return {"same": False, "reason": "size or format differs", "ratio": 1.0, "box": None}
    changed, box = 0, None
    for y in range(ha):
        for x in range(wa):
            if any(mx <= x < mx + mw and my <= y < my + mh for mx, my, mw, mh in masks):
                continue
            a, b = ra[y][x * ca:(x + 1) * ca], rb[y][x * ca:(x + 1) * ca]
            if any(abs(p - q) > channel_tolerance for p, q in zip(a, b)):
                changed += 1
                box = (x, y, x, y) if box is None else (min(box[0], x), min(box[1], y),
                                                        max(box[2], x), max(box[3], y))
    ratio = changed / float(wa * ha)
    return {"same": ratio <= max_ratio, "reason": "", "ratio": ratio, "box": box}


def encode_png(width, height, pixels, channels=3):
    """A PNG from rows of tuples. Used by tests and fixtures."""
    raw = b"".join(b"\x00" + bytes(v for px in row for v in px) for row in pixels)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(
            ">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    return PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) \
        + chunk(b"IEND", b"")


def check_golden_change(changed_paths, goldens, author, approvers):
    """Who may approve a changed reference image.

    `goldens` are the reference image paths. A change to one needs an approver
    who is not `author`. Returns problems; empty means fine.
    """
    touched = sorted(p for p in changed_paths if p in set(goldens))
    if not touched:
        return []
    if not [a for a in approvers if a and a != author]:
        return ["reference image changed without an approval from someone other than the "
                "author: " + ", ".join(touched)]
    return []


# Motion

def check_motion(samples, definition, reduced_motion=False, tolerance_ms=1):
    """Check sampled animation values against a catalog motion entry.

    `samples` is a list of `(time_ms, progress)` taken with a controlled clock.
    A normal run needs a start sample at 0 with progress 0, at least one
    intermediate sample, and an end sample at the catalog duration with
    progress 1. With reduced motion the animation ends at once, with no
    intermediate sample.
    """
    found = []
    if not samples:
        return ["no samples"]
    samples = sorted(samples)
    first, last = samples[0], samples[-1]
    if first[0] != 0 or first[1] != 0:
        found.append("the animation does not start at time 0 with progress 0")
    if reduced_motion:
        if len(samples) > 2 or last[0] > tolerance_ms:
            found.append("reduced motion still animates")
        if last[1] != 1:
            found.append("reduced motion does not reach the final value")
        return found
    duration = definition["durationMs"]
    if abs(last[0] - duration) > tolerance_ms:
        found.append("the animation ends at %s ms, the catalog says %s ms" % (last[0], duration))
    if last[1] != 1:
        found.append("the animation does not reach the final value")
    middle = samples[1:-1]
    if duration > 0 and not middle:
        found.append("no intermediate sample")
    if any(not 0 < p < 1 for _, p in middle) and "spring" not in str(definition.get("easing")):
        found.append("an intermediate value is outside 0 to 1 for a non spring easing")
    if any(b[1] < a[1] for a, b in zip(samples, samples[1:])) \
            and "spring" not in str(definition.get("easing")):
        found.append("progress goes backwards")
    return found
