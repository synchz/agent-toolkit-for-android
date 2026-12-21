"""Tests of the design catalog, visual input, layout, image and motion checks."""

import copy
import struct
import sys
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import designcheck as dc  # noqa: E402

CATALOG = {
    "colors": {"primary": "#112233", "surface": "#FFFFFF"},
    "spacing": {"small": 8, "medium": 16},
    "shapes": {"card": 12},
    "typography": {"title": {"size": 20, "weight": 700}},
    "motion": {"standard": {"durationMs": 300, "easing": "ease-out"},
               "bounce": {"durationMs": 400, "easing": "spring"}},
    "components": {"Card": {"variants": ["filled", "outlined"]}, "Button": {"variants": ["text"]}},
}


class CatalogCase(unittest.TestCase):
    def test_valid_catalog(self):
        self.assertEqual(dc.check_catalog(CATALOG), [])

    def test_duplicates_and_bad_values(self):
        bad = copy.deepcopy(CATALOG)
        bad["colors"]["accent"] = "#112233"
        bad["spacing"]["tiny"] = 8
        bad["colors"]["broken"] = "red"
        bad["spacing"]["neg"] = -1
        bad["typography"]["x"] = {"size": 1}
        bad["motion"]["m"] = {"durationMs": -5}
        bad["components"]["C"] = {}
        found = " | ".join(dc.check_catalog(bad))
        for part in ("duplicate colors", "duplicate spacing", "broken is not", "neg is not",
                     "typography x", "motion m needs a non-negative", "motion m needs an easing",
                     "component C"):
            self.assertIn(part, found)

    def test_not_an_object(self):
        self.assertTrue(dc.check_catalog([]))


class ResolveCase(unittest.TestCase):
    def test_exact_variant_new_and_exception(self):
        elements = [{"id": "a", "component": "Card", "variant": "filled"},
                    {"id": "b", "component": "Card", "variant": "glass"},
                    {"id": "c", "component": "Slider"},
                    {"id": "d", "component": "Slider", "exception": "legal text, approved"}]
        result = dc.resolve(elements, CATALOG)
        self.assertEqual([e["result"] for e in result["elements"]],
                         ["exact", "variant", "new", "exception"])
        self.assertEqual(result["needsDecision"], ["b", "c"])

    def test_literals_are_traced_to_tokens(self):
        element = {"id": "a", "component": "Card", "props": {
            "backgroundColor": "#ffffff", "padding": 16, "margin": 13,
            "borderColor": "token:primary", "gap": "token:huge"}}
        result = dc.resolve([element], CATALOG)
        entry = result["elements"][0]
        self.assertEqual(entry["useTokens"], [{"prop": "backgroundColor", "token": "surface"},
                                              {"prop": "padding", "token": "medium"}])
        self.assertEqual(entry["openLiterals"], ["margin"])
        self.assertEqual(result["problems"], ["a: unknown token huge"])
        self.assertEqual(result["needsDecision"], ["a"])

    def test_inferred_elements_are_marked_and_states_listed(self):
        result = dc.resolve([{"id": "a", "component": "Card", "inferred": True}], CATALOG)
        self.assertTrue(result["elements"][0]["inferred"])
        self.assertEqual(dc.missing_states(["success", "loading"]), ["empty", "error", "offline"])
        self.assertEqual(dc.missing_states(dc.REQUIRED_STATES), [])


def layout(**overrides):
    items = [{"id": "title", "x": 16, "y": 16, "w": 200, "h": 24, "textSize": 20, "colorToken": "primary"},
             {"id": "list", "x": 16, "y": 56, "w": 328, "h": 400, "colorToken": "surface"},
             {"id": "button", "x": 16, "y": 472, "w": 120, "h": 40, "colorToken": "primary"}]
    for id_, changes in overrides.items():
        for item in items:
            if item["id"] == id_:
                item.update(changes)
    return items


class LayoutCase(unittest.TestCase):
    def test_same_layout(self):
        self.assertEqual(dc.compare_layouts(layout(), layout()), [])

    def test_small_drift_within_tolerance(self):
        self.assertEqual(dc.compare_layouts(layout(), layout(list={"y": 56.5})), [])

    def test_geometry_style_and_missing(self):
        actual = layout(title={"textSize": 18, "colorToken": "surface"}, list={"w": 300})
        actual = [e for e in actual if e["id"] != "button"] + [{"id": "extra", "x": 0, "y": 0, "w": 1, "h": 1}]
        kinds = {(d["id"], d["kind"], d.get("property")) for d in dc.compare_layouts(layout(), actual)}
        self.assertIn(("title", "style", "textSize"), kinds)
        self.assertIn(("title", "style", "colorToken"), kinds)
        self.assertIn(("list", "geometry", "w"), kinds)
        self.assertIn(("button", "missing", None), kinds)
        self.assertIn(("extra", "unexpected", None), kinds)

    def test_spacing_regression_between_siblings(self):
        actual = layout(list={"y": 72, "h": 384})  # the gap after the title grew from 16 to 32
        diffs = dc.compare_layouts(layout(), actual)
        spacing = [d for d in diffs if d["kind"] == "spacing"]
        self.assertEqual([(d["id"], d["property"], d["expected"], d["actual"]) for d in spacing],
                         [("list", "vertical", 16, 32)])

    def test_two_screens_with_one_theme_share_tokens(self):
        second = [dict(e, id=e["id"] + "2") for e in layout()]
        tokens = lambda screen: {e.get("colorToken") for e in screen}  # noqa: E731
        self.assertEqual(tokens(layout()), tokens(second))
        self.assertTrue(tokens(second) <= set(CATALOG["colors"]))


def png(width, height, pixel_fn, channels=3):
    return dc.encode_png(width, height, [[pixel_fn(x, y) for x in range(width)]
                                         for y in range(height)], channels)


class ImageCase(unittest.TestCase):
    def test_identical_images(self):
        data = png(8, 8, lambda x, y: (10, 20, 30))
        result = dc.image_diff(data, data)
        self.assertEqual((result["same"], result["ratio"], result["box"]), (True, 0.0, None))

    def test_difference_box_and_ratio(self):
        a = png(10, 10, lambda x, y: (0, 0, 0))
        b = png(10, 10, lambda x, y: (255, 0, 0) if 2 <= x <= 3 and 4 <= y <= 5 else (0, 0, 0))
        result = dc.image_diff(a, b)
        self.assertEqual((result["same"], result["ratio"], result["box"]), (False, 0.04, (2, 4, 3, 5)))

    def test_mask_tolerance_and_allowed_ratio(self):
        a = png(10, 10, lambda x, y: (0, 0, 0))
        b = png(10, 10, lambda x, y: (255, 0, 0) if x < 2 and y < 2 else (0, 0, 0))
        self.assertTrue(dc.image_diff(a, b, masks=[(0, 0, 2, 2)])["same"])
        self.assertTrue(dc.image_diff(a, b, max_ratio=0.04)["same"])
        self.assertFalse(dc.image_diff(a, b, max_ratio=0.03)["same"])
        c = png(10, 10, lambda x, y: (3, 0, 0))
        self.assertTrue(dc.image_diff(a, c, channel_tolerance=3)["same"])
        self.assertFalse(dc.image_diff(a, c, channel_tolerance=2)["same"])

    def test_size_mismatch_is_never_the_same(self):
        a, b = png(4, 4, lambda x, y: (0, 0, 0)), png(5, 4, lambda x, y: (0, 0, 0))
        self.assertFalse(dc.image_diff(a, b)["same"])

    def test_rgba_and_prediction_filters(self):
        rgba = png(3, 3, lambda x, y: (x, y, 9, 255), channels=4)
        self.assertEqual(dc.read_png(rgba)[2], 4)
        # A hand built image using the sub and up filters.
        width, height = 4, 2
        rows = [[(i * 10, i * 5, i) for i in range(width)], [(i * 10 + 1, i * 5, i) for i in range(width)]]
        flat = [bytes(v for px in row for v in px) for row in rows]
        sub = bytearray([1])
        for i, value in enumerate(flat[0]):
            sub.append((value - (flat[0][i - 3] if i >= 3 else 0)) & 255)
        up = bytearray([2]) + bytearray((flat[1][i] - flat[0][i]) & 255 for i in range(len(flat[1])))

        def chunk(kind, body):
            return struct.pack(">I", len(body)) + kind + body + struct.pack(
                ">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        data = dc.PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) \
            + chunk(b"IDAT", zlib.compress(bytes(sub + up))) + chunk(b"IEND", b"")
        _, _, _, decoded = dc.read_png(data)
        self.assertEqual([bytes(r) for r in decoded], flat)

    def test_bad_files(self):
        good = png(2, 2, lambda x, y: (0, 0, 0))
        for data in (b"", b"not a png", good[:20], dc.PNG_SIGNATURE):
            with self.subTest(data[:8]), self.assertRaises((ValueError, zlib.error, struct.error)):
                dc.read_png(data)


class GoldenCase(unittest.TestCase):
    def test_author_cannot_approve_a_changed_reference(self):
        goldens = ["ref/home.png", "ref/detail.png"]
        self.assertEqual(dc.check_golden_change(["app/A.kt"], goldens, "worker", []), [])
        self.assertTrue(dc.check_golden_change(["ref/home.png"], goldens, "worker", []))
        self.assertTrue(dc.check_golden_change(["ref/home.png"], goldens, "worker", ["worker", None]))
        self.assertEqual(dc.check_golden_change(["ref/home.png"], goldens, "worker", ["reviewer"]), [])

    def test_problem_names_every_changed_reference(self):
        goldens = ["ref/home.png", "ref/detail.png"]
        found = dc.check_golden_change(["ref/detail.png", "ref/home.png", "app/A.kt"], goldens,
                                       "worker", ["", "worker"])
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].endswith("ref/detail.png, ref/home.png"))


class PipelineReuseCase(unittest.TestCase):
    """The behavior ui_pipeline.py relies on when it reuses these checks."""

    def test_image_diff_ratio_and_tolerance(self):
        white = [[(255, 255, 255)] * 4 for _ in range(4)]
        changed = [row[:] for row in white]
        changed[0][0] = (250, 255, 255)
        a, b = dc.encode_png(4, 4, white), dc.encode_png(4, 4, changed)
        self.assertEqual(dc.image_diff(a, b)["ratio"], 1 / 16.0)
        self.assertTrue(dc.image_diff(a, b, channel_tolerance=5)["same"])
        self.assertFalse(dc.image_diff(a, b, channel_tolerance=4)["same"])
        self.assertTrue(dc.image_diff(a, b, max_ratio=1 / 16.0)["same"])

    def test_resolve_marks_inferred_and_token_literals(self):
        traced = dc.resolve([{"id": "a", "component": "Card", "inferred": True,
                              "props": {"color": "#112233", "padding": 16}}], CATALOG)
        entry = traced["elements"][0]
        self.assertTrue(entry["inferred"])
        self.assertEqual(sorted(t["token"] for t in entry["useTokens"]), ["medium", "primary"])


class MotionCase(unittest.TestCase):
    STD = CATALOG["motion"]["standard"]

    def test_good_animation(self):
        samples = [(0, 0), (150, 0.6), (300, 1)]
        self.assertEqual(dc.check_motion(samples, self.STD), [])

    def test_duration_regression(self):
        found = dc.check_motion([(0, 0), (250, 0.7), (500, 1)], self.STD)
        self.assertTrue(any("ends at 500 ms" in p for p in found))

    def test_missing_start_end_and_middle(self):
        self.assertTrue(dc.check_motion([(10, 0.2), (300, 1)], self.STD))
        self.assertTrue(any("final value" in p for p in dc.check_motion([(0, 0), (150, 0.5), (300, 0.9)], self.STD)))
        self.assertTrue(any("intermediate" in p for p in dc.check_motion([(0, 0), (300, 1)], self.STD)))
        self.assertEqual(dc.check_motion([], self.STD), ["no samples"])

    def test_overshoot_and_backwards_progress(self):
        self.assertTrue(any("outside" in p for p in dc.check_motion([(0, 0), (100, 1.2), (300, 1)], self.STD)))
        self.assertTrue(any("backwards" in p for p in dc.check_motion(
            [(0, 0), (100, 0.6), (200, 0.4), (300, 1)], self.STD)))

    def test_spring_may_overshoot(self):
        spring = CATALOG["motion"]["bounce"]
        self.assertEqual(dc.check_motion([(0, 0), (200, 1.15), (400, 1)], spring), [])

    def test_spring_easing_name_is_case_insensitive(self):
        for easing in ("SpringSpec", "Spring", "customSPRING"):
            with self.subTest(easing=easing):
                token = {"durationMs": 400, "easing": easing}
                self.assertEqual(dc.check_motion(
                    [(0, 0), (150, 1.15), (250, 0.95), (400, 1)], token), [])

    def test_reduced_motion(self):
        self.assertEqual(dc.check_motion([(0, 0), (0, 1)], self.STD, reduced_motion=True), [])
        self.assertTrue(dc.check_motion([(0, 0), (150, 0.5), (300, 1)], self.STD, reduced_motion=True))
        self.assertTrue(dc.check_motion([(0, 0), (0, 0.5)], self.STD, reduced_motion=True))


if __name__ == "__main__":
    unittest.main()
