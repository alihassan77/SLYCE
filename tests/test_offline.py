"""SLYCE tests that need no Photoshop and no PSD: made-up images and layer trees.

    python tests/test_offline.py          (about a minute; numpy comparisons are skipped without numpy)

They check that the numpy fast paths give exactly the pure-Python results, that slicing and duplicates find what
they should on drawn shapes, and the guards around names, rules files, sheets and the results memo. The PSD
regression test is `python scripts/slyce.py test`.
"""
import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import slyce                 # noqa: E402
import slyce_dupes as D      # noqa: E402
import slyce_fast as F       # noqa: E402
import slyce_imaging as I    # noqa: E402
import slyce_memo as M       # noqa: E402
import slyce_plan            # noqa: E402
import slyce_png as P        # noqa: E402
import slyce_process as PR   # noqa: E402
import slyce_rules           # noqa: E402
import slyce_shapes as SH    # noqa: E402
import slyce_sheet           # noqa: E402

HAS_NUMPY = F.np is not None


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---------- made-up images ----------

def noise(rnd, w, h, alpha_holes=0.0, grey=False):
    px = bytearray(rnd.getrandbits(8) for _ in range(w * h * 4))
    for i in range(0, len(px), 4):
        if grey:
            px[i + 1] = px[i + 2] = px[i]
        if rnd.random() < alpha_holes:
            px[i + 3] = 0
    return P.Img(w, h, px)


def rounded_box(w, h, r, col, wobble=0, rnd=None, border=3, border_col=(20, 20, 20, 255)):
    """A filled rounded box with a darker border: a typical 9-slice candidate."""
    img = I.draw_shape("roundedRect", w, h, r, border_col)
    inner = I.draw_shape("roundedRect", w - 2 * border, h - 2 * border, max(0, r - border), col)
    I.alpha_over(img, inner, border, border)
    if wobble and rnd:
        for i in range(0, len(img.px), 4):
            if img.px[i + 3] == 255 and rnd.random() < 0.2:
                img.px[i] = max(0, min(255, img.px[i] + rnd.randint(-wobble, wobble)))
    return img


def arrow(w, h, col=(200, 60, 40, 255)):
    """An asymmetric shape (so rotation and mirroring matter)."""
    img = P.Img(w, h)
    for y in range(h):
        for x in range(w):
            tail = x < w * 0.6 and abs(y - h / 2.0) < h * 0.15
            head = x >= w * 0.6 and abs(y - h / 2.0) < (w - x) * 0.9
            fin = x < w * 0.2 and h * 0.1 <= y < h / 2.0      # on one side only: no mirror symmetry
            if tail or head or fin:
                o = (y * w + x) * 4
                img.px[o:o + 4] = bytes(col)
    return img


def both(fn):
    """fn() with numpy, then without; returns both results."""
    saved = F.ENABLED
    try:
        F.ENABLED = True
        a = fn()
        F.ENABLED = False
        b = fn()
    finally:
        F.ENABLED = saved
    return a, b


def plain(v):
    if isinstance(v, P.Img):
        return v.digest()
    if isinstance(v, dict):
        return dict((k, plain(x)) for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return type(v)(plain(x) for x in v)
    return v


# ---------- numpy vs pure Python ----------

@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class NumpySameAsPure(unittest.TestCase):
    def setUp(self):
        M.open_memo(None)
        self.rnd = random.Random(5)

    def same(self, fn, what):
        a, b = both(fn)
        self.assertEqual(plain(a), plain(b), what)

    def test_slicing(self):
        r = self.rnd
        for k in range(60):
            w, h = r.randint(8, 60), r.randint(8, 60)
            img = rounded_box(w, h, r.choice([0, 3, 8]), (r.randint(0, 255), 90, 200, r.choice([255, 140, 40])), 3, r) \
                if k % 2 else noise(r, w, h, 0.3)
            tol = r.choice([0, 2, 6])
            self.same(lambda: I.decide_slice(img, tol), "decide_slice %dx%d" % (w, h))
            self.same(lambda: I.header_split(img), "header_split")
            self.same(lambda: I.is_flat(img, 6), "is_flat")
            other = noise(r, w, h, 0.5)
            self.same(lambda: I.max_difference(img, other), "max_difference")

    def test_shapes_and_measures(self):
        r = self.rnd
        for k in range(40):
            w, h = r.randint(1, 50), r.randint(1, 50)
            col = (r.randint(0, 255), r.randint(0, 255), r.randint(0, 255), r.randint(0, 255))
            radius = r.choice([None, 0, 4, 9.5])
            for shape in ("ellipse", "roundedRect", "rect"):
                self.same(lambda: I.draw_shape(shape, w, h, radius, col), "draw_shape")
            img = noise(r, w, h, 0.4)
            self.same(lambda: I.moments(img), "moments")
            self.same(lambda: I.radial_profile(img), "radial_profile")
            self.same(lambda: SH._row_insets(img, 128), "row_insets")
            self.same(lambda: SH.fit_shape(I.draw_shape("ellipse", w, h, None, (255, 255, 255, 255))), "fit_shape")

    def test_tints_copies_and_compositing(self):
        r = self.rnd
        for k in range(40):
            w, h = r.randint(1, 40), r.randint(1, 40)
            a, b = noise(r, w, h, 0.3, grey=k % 2 == 0), noise(r, w, h, 0.3)
            self.same(lambda: D._tint_for(a, b), "tint_for")
            self.same(lambda: D._tinted(a, (200, 100, 50, 255)), "tinted")
            self.same(lambda: D._exact_equal(a, b), "exact_equal")
            self.same(lambda: D._exact_equal(a, a), "exact_equal self")
            ox, oy = r.randint(-20, 20), r.randint(-20, 20)

            def over():
                d = P.Img(b.w, b.h, bytearray(b.px))
                I.alpha_over(d, a, ox, oy)
                return d

            self.same(over, "alpha_over")

            def cover():
                cv = PR.Canvas({"x": 3, "y": -2, "width": 30, "height": 25})
                cv.m = bytearray(r2 % 3 == 0 for r2 in range(30 * 25))
                return cv.covered_fraction(a, ox, oy), bytes((cv.add(a, ox, oy), cv.m)[1])

            self.same(cover, "covered_fraction / add")

    def test_duplicate_search_and_resize(self):
        src = arrow(40, 30)
        tgt = I.draw_transformed(src, 33, 0.8, True, 40, 40, 0, 0)
        self.same(lambda: D._match_duplicate(src, tgt, 0.9), "match_duplicate")
        img = noise(self.rnd, 57, 33)
        self.same(lambda: P.resize_area(img, 20, 13), "resize_area")

    def test_gradient_box(self):
        g = {"type": "linear", "angle": 90, "colorStops": [{"location": 0, "color": "#FF0000"}, {"location": 1, "color": "#0000FF"}],
             "alphaStops": [{"location": 0, "opacity": 100}, {"location": 1, "opacity": 60}]}
        m = SH.map_gradient(g)
        mask = I.draw_shape("roundedRect", 50, 30, 8, (255, 255, 255, 255))
        frame = rounded_box(50, 30, 8, (0, 0, 0, 0))
        self.same(lambda: SH.rebuild_gradient_box(m, P.Img(54, 34), -2, -2, mask, 0, 0, frame, 0, 0,
                                                  {"x": 0, "y": 0, "width": 50, "height": 30}), "rebuild_gradient_box")

    def test_png_read(self):
        tmp = tempfile.mkdtemp()
        try:
            img = noise(self.rnd, 31, 17, 0.2)
            path = os.path.join(tmp, "a.png")
            P.write_png(path, img)
            self.same(lambda: P.read_png(path), "read_png")
            self.assertEqual(P.read_png(path).digest(), img.digest())
        finally:
            shutil.rmtree(tmp)


# ---------- what slicing and duplicates find ----------

class Finds(unittest.TestCase):
    def test_shadow_turns_white_at_full_strength(self):
        img = P.Img(2, 1, bytearray([86, 154, 236, 100, 0, 0, 0, 0]))
        w = PR.white_shadow(img, 50)
        self.assertEqual(list(w.px), [255, 255, 255, 200, 0, 0, 0, 0])

    def test_same_shadow_in_two_colours_is_one_sprite(self):
        a = P.Img(4, 4, bytearray([255, 255, 255, 120] * 16))
        b = P.Img(4, 4, bytearray([255, 255, 255, 124] * 16))
        def cand(name, img):
            return {"el": {"name": name, "shadowOf": {"color": "#569AEC"}}, "dup": None,
                    "sprites": [{"img": img, "borders": None}], "treatment": "whole", "review": []}
        x, y = cand("Icon-League-Shadow", a), cand("Icon-League-Self-Shadow", b)
        D._shadow_copies([x, y])
        self.assertIsNone(x["dup"])
        self.assertEqual(y["dup"]["source"], "Icon-League-Shadow")

    def test_coloured_drop_shadow_is_split_black_is_kept(self):
        doc = {"width": 400, "height": 400, "mode": "RGB", "resolution": 72, "bitsPerChannel": 8}
        def fx(col):
            return [{"type": "dropShadow", "psKey": "dropShadow", "params": {"enabled": True, "color": col,
                     "opacity": {"value": 80, "unit": "percentUnit"}}}]
        a, b = layer(5, "Shield", 50), layer(6, "Star", 150)
        a["effects"], b["effects"] = fx("#569AEC"), fx("#101010")
        tmp = tempfile.mkdtemp()
        try:
            plan = slyce_plan.make_plan({"document": doc, "layers": [a, b]}, slyce_rules.load(tmp), "r", "T")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        names = [e["name"] for e in plan["elements"]]
        self.assertIn("Shield-Shadow", names)
        self.assertNotIn("Star-Shadow", names)
        sh = [e for e in plan["elements"] if e["name"] == "Shield-Shadow"][0]
        self.assertEqual((sh["variant"], sh["shadowOf"]["color"], sh["shadowOf"]["opacity"]), ("shadow", "#569AEC", 80))

    def test_named_copy_becomes_the_source(self):
        img = P.Img(8, 8, bytearray([200, 40, 40, 255] * 64))
        def cand(name, renamed=False, reuse=None, dup=None):
            return {"el": {"name": name, "renamed": renamed, "reuse": reuse}, "dup": dup,
                    "sprites": [{"img": img, "borders": None}], "treatment": "whole", "review": []}
        same = lambda: {"source": "Frame3", "match": "exact", "transform": "id", "scale": 1.0, "angle": 0, "flip": False, "similarity": 1.0}
        raw = cand("Frame3")
        named = cand("Frame-Avatar-Green", renamed=True, dup=same())
        other = cand("Frame3-2", reuse="Frame-Avatar-Green", dup=same())
        D._named_source([raw, named, other])
        self.assertIsNone(named["dup"])
        self.assertEqual(raw["dup"]["source"], "Frame-Avatar-Green")
        self.assertEqual(other["dup"]["source"], "Frame-Avatar-Green")

    def setUp(self):
        M.open_memo(None)

    def test_box_slices_and_round_trips(self):
        box = rounded_box(120, 60, 10, (60, 140, 220, 255))
        res = I.decide_slice(box, 2, 4)
        self.assertEqual(res["kind"], "sliced9")
        self.assertLess(res["img"].w, 40)
        self.assertLess(res["img"].h, 40)
        self.assertLessEqual(res["maxError"], 2)

    def test_noise_does_not_slice(self):
        self.assertIsNone(I.decide_slice(noise(random.Random(1), 50, 50), 2, 4)["kind"])

    def test_flat_circle_is_flat(self):
        flat, col = I.is_flat(I.draw_shape("ellipse", 40, 40, None, (10, 200, 30, 255)), 6)
        self.assertTrue(flat)
        self.assertEqual(col, (10, 200, 30, 255))

    def test_exact_and_rotated_copies(self):
        src = arrow(40, 30)
        self.assertEqual(D.match_duplicate(src, P.flip_h(src), 0.96)["match"], "exact")
        turned = I.draw_transformed(src, 40, 1.0, False, 50, 50, 0, 0)
        m = D.match_duplicate(src, turned, 0.96)
        self.assertIsNotNone(m)
        self.assertAlmostEqual(m["angle"] % 360, 40, delta=3)

    def test_different_shape_is_not_a_copy(self):
        self.assertIsNone(D.match_duplicate(arrow(40, 30), I.draw_shape("ellipse", 36, 36, None, (200, 60, 40, 255)), 0.96))


# ---------- results memo ----------

class Memo(unittest.TestCase):
    def test_same_results_from_memo(self):
        tmp = tempfile.mkdtemp()
        try:
            box = rounded_box(90, 40, 8, (60, 140, 220, 255))
            src = arrow(40, 30)
            tgt = I.draw_transformed(src, 20, 0.9, False, 40, 40, 0, 0)
            M.open_memo(tmp)
            first = plain((I.decide_slice(box), I.header_split(box), D.match_duplicate(src, tgt, 0.9)))
            M.save()
            M.open_memo(tmp)
            again = plain((I.decide_slice(box), I.header_split(box), D.match_duplicate(src, tgt, 0.9)))
            self.assertEqual(first, again)
            self.assertEqual(len(json.loads(read(os.path.join(tmp, M.NAME)))["results"]), 3)
        finally:
            M.open_memo(None)
            shutil.rmtree(tmp)


# ---------- names, rules, sheets, messages ----------

def layer(i, name, y):
    b = {"x": 10, "y": y, "width": 40, "height": 40}
    return {"id": i, "name": name, "kind": "pixel", "parentId": None, "visible": True, "opacity": 100, "fillOpacity": 100,
            "blendMode": "normal", "bounds": b, "boundsWithEffects": b, "effects": [], "clipped": False, "hasMask": False,
            "hasVectorMask": False, "isBackground": False, "order": i, "path": [], "text": None, "shape": None,
            "smartObject": None, "adjustment": None, "composition": None, "artboard": None, "thumb": None}


class NamesRulesSheets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_numbered_names_stay_with_their_layers(self):
        rules = slyce_rules.load(self.tmp)
        doc = {"width": 400, "height": 400, "mode": "RGB", "resolution": 72, "bitsPerChannel": 8}
        first = [layer(5, "Icon", 50), layer(6, "Icon", 120), layer(7, "Icon", 190)]
        names = slyce_plan.plan_names(slyce_plan.make_plan({"document": doc, "layers": first}, rules, "r1", "T"))
        self.assertEqual(names, {"5": "Icon", "6": "Icon-2", "7": "Icon-3"})
        added = slyce_plan.make_plan({"document": doc, "layers": [layer(9, "Icon", 260)] + first}, rules, "r2", "T", names)
        self.assertEqual(slyce_plan.plan_names(added), {"9": "Icon-4", "5": "Icon", "6": "Icon-2", "7": "Icon-3"})
        stale = dict(names, **{"5.p0": "Icon-9"})          # a part that no longer exists reserves nothing
        self.assertEqual(slyce_plan.plan_names(slyce_plan.make_plan({"document": doc, "layers": first}, rules, "r", "T", stale)), names)
        removed = slyce_plan.make_plan({"document": doc, "layers": first[1:]}, rules, "r3", "T", names)
        self.assertEqual(slyce_plan.plan_names(removed), {"6": "Icon-2", "7": "Icon-3"})

    def test_rename_rule_beats_a_remembered_name(self):
        doc = {"width": 400, "height": 400, "mode": "RGB", "resolution": 72, "bitsPerChannel": 8}
        tree = {"document": doc, "layers": [layer(5, "Chest", 50), layer(6, "Chest", 120)]}
        old = {"5": "Chest-Reward", "6": "Chest-Reward-2"}   # the last plan had them the other way round
        with open(slyce_rules.rules_path(self.tmp), "w") as f:
            json.dump({"rename": {"id:6": "Chest-Reward", "id:5": "Chest-Reward-2"}}, f)
        names = slyce_plan.plan_names(slyce_plan.make_plan(tree, slyce_rules.load(self.tmp), "r", "T", old))
        self.assertEqual(names, {"5": "Chest-Reward-2", "6": "Chest-Reward"})

    def test_bad_rules_json_names_the_line(self):
        with open(slyce_rules.rules_path(self.tmp), "w") as f:
            f.write('{\n  "ignore": ["a"],\n  "keep": [\n}\n')
        with self.assertRaises(SystemExit) as e:
            slyce_rules.load(self.tmp)
        self.assertIn("line 4", str(e.exception))

    def test_unsafe_names_and_paths_refused(self):
        with open(slyce_rules.rules_path(self.tmp), "w") as f:
            json.dump({"rename": {"id:1": "../Evil"}}, f)
        with self.assertRaises(SystemExit):
            slyce_rules.load(self.tmp)
        for rel in ("Sprites/../x.png", "Sprites/a b.png", "Other/x.png", "Sprites/x.txt"):
            with self.assertRaises(SystemExit):
                slyce_rules.safe_path(self.tmp, rel)
        self.assertTrue(slyce_rules.safe_path(self.tmp, "Sprites/Room/Btn-Play.png").endswith("Btn-Play.png"))

    def test_rule_add_checks_before_writing(self):
        slyce_rules.edit(self.tmp, "add", batch={"rename": {"id:3": "Btn-Play"}, "ignore": ["Ref*"]})
        data = json.loads(read(slyce_rules.rules_path(self.tmp)))
        self.assertEqual(data["rename"]["id:3"], "Btn-Play")
        self.assertNotIn("_help", data)
        before = read(slyce_rules.rules_path(self.tmp))
        with self.assertRaises(SystemExit):
            slyce_rules.edit(self.tmp, "add", batch={"ignore": ["Mock*"], "rename": {"id:4": "bad name"}})
        self.assertEqual(read(slyce_rules.rules_path(self.tmp)), before)

    def test_sheet_pages(self):
        items = [(arrow(30, 20), {"name": "E%d" % i}) for i in range(40)]
        pages = slyce_sheet.make_sheet(items, os.path.join(self.tmp, "plan_sheet.png"))
        self.assertEqual([os.path.basename(p) for p in pages], ["plan_sheet-1.png", "plan_sheet-2.png"])
        index = json.loads(read(os.path.join(self.tmp, "plan_sheet.json")))
        self.assertEqual(index["items"][36]["n"], 37)
        self.assertEqual(index["items"][36]["page"], 2)

    def test_messages_collapse(self):
        lines = ["Booster-%s is soft; check it" % n for n in ("Hand", "Shuffle", "Bomb")] + ["something else"]
        out = slyce.collapse(lines)
        self.assertEqual(len(out), 2)
        self.assertIn("Booster-Shuffle", out[0])



class Checks(unittest.TestCase):
    """slyce_verify on a deliberately broken export: each broken rule is reported."""

    def test_broken_export_is_caught(self):
        import slyce_verify
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "Sprites"))
            def png(name, size, colour=(200, 40, 40, 255)):
                P.write_png(os.path.join(tmp, "Sprites", name + ".png"), P.Img(size, size, bytearray(colour * size * size)))
                return "Sprites/%s.png" % name
            base = {"purpose": "main", "kind": "whole", "role": "art", "scale": 1.0, "notes": [], "sizing": ""}
            sprites = [
                dict(base, name="Layer-3", file=png("Layer-3", 64), layerId=1, texture={"width": 64, "height": 64}, digest="a"),
                dict(base, name="Icon-Gone", file="Sprites/Icon-Gone.png", layerId=2, texture={"width": 64, "height": 64}),
                dict(base, name="Icon-Twin", file=png("Icon-Twin", 64), layerId=3, texture={"width": 64, "height": 64}, digest="a"),
                dict(base, name="Icon-Cut", file=png("Icon-Cut", 64), layerId=4, texture={"width": 64, "height": 64},
                     borders={"left": 8, "right": 8, "top": 8, "bottom": 8}, digest="b"),
                dict(base, name="Icon-Small", file=png("Icon-Small", 64), layerId=5, texture={"width": 64, "height": 64},
                     scale=0.74, sizing="2^round(log2(86)); downscaled to fit", digest="c"),
                dict(base, name="Box-Flat", role="box", file=png("Box-Flat", 32), layerId=6, texture={"width": 32, "height": 32}, digest="d"),
            ]
            res = slyce_verify.verify(tmp, {"sprites": sprites, "elements": [], "duplicates": []})
            text = "\n".join(res["issues"])
            self.assertFalse(res["pass"])
            for want in ("raw Photoshop name", "Icon-Gone.png is missing", "same pixels as Layer-3", "is sliced",
                         "never shrunk"):
                self.assertIn(want, text)
            self.assertTrue(any("Box-Flat" in l and "flat colour" in l for l in res["look"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Snapshots(unittest.TestCase):
    """slyce_snapshot on made-up rasters: a UI section flattened into one layer is a snapshot, one object is not."""

    def img(self, w, h):
        return P.Img(w, h, bytearray(w * h * 4))

    def rect(self, im, x0, y0, x1, y1, c):
        for y in range(y0, y1):
            for x in range(x0, x1):
                im.px[(y * im.w + x) * 4:(y * im.w + x) * 4 + 4] = bytes(c)

    def test_verdicts(self):
        import slyce_snapshot as S
        strip = self.img(240, 60)                          # a bar holding 4 items side by side
        self.rect(strip, 0, 0, 240, 60, (90, 70, 200, 255))
        for k in range(4):
            self.rect(strip, 20 + 55 * k, 12, 55 + 55 * k, 48, (250, 200, 40, 255))
        self.assertEqual(S.classify(strip)[0], "snapshot")
        ribbon = self.img(240, 60)                         # one plain box: a ribbon or a bar
        self.rect(ribbon, 0, 0, 240, 60, (250, 190, 30, 255))
        self.assertEqual(S.classify(ribbon)[0], "export")
        icon = self.img(100, 100)                          # one box with one feature: an icon
        self.rect(icon, 0, 0, 100, 100, (230, 230, 250, 255))
        self.rect(icon, 40, 30, 60, 70, (30, 20, 60, 255))
        self.assertEqual(S.classify(icon)[0], "export")
        dots = self.img(200, 60)                           # soft see-through dots: an effect, not objects
        for k in range(4):
            self.rect(dots, 10 + 50 * k, 20, 40 + 50 * k, 50, (80, 40, 160, 150))
        self.assertEqual(S.classify(dots)[0], "export")
        row = self.img(200, 60)                            # 3+ similar solid objects apart from each other
        for k in range(4):
            self.rect(row, 10 + 50 * k, 15, 40 + 50 * k, 45, (240, 180, 30, 255))
        self.assertEqual(S.classify(row)[0], "snapshot")


class TestNamedLookAlikes(unittest.TestCase):
    """A middle tab and a rounded last tab look 96% alike, but the plan names them as two things (Cone Craze)."""

    def test_named_apart(self):
        import slyce_dupes as D
        el = lambda n, r=True: {"name": n, "renamed": r}
        self.assertTrue(D._named_apart(el("Btn-Tab-Middle"), el("Btn-Tab-Last")))
        self.assertFalse(D._named_apart(el("Light-1"), el("Light-2")))          # instance numbers: one thing
        self.assertFalse(D._named_apart(el("Btn-Tab-Middle"), el("Shape-4", False)))

    def test_only_unscaled_matches(self):
        import slyce_dupes as D
        self.assertTrue(D._unscaled({"scale": 1.0, "angle": 359.8}))
        self.assertFalse(D._unscaled({"scale": 0.93, "angle": 0}))              # a smaller tick is still that tick
        self.assertFalse(D._unscaled({"scale": 1.0, "angle": 30}))


class TestReviewBrief(unittest.TestCase):
    def test_brief_names_every_sprite_and_skip(self):
        import tempfile
        import slyce_review_brief as B
        box = {"x": 1, "y": 2, "width": 30, "height": 40}
        m = {"verify": {"pass": True, "look": ["check me"]}, "warnings": [], "elements": [],
             "sprites": [{"name": "Btn-Play", "layerId": 7, "role": "box", "kind": "sliced3", "placed": box, "texture": {"width": 64}, "scale": 1.0}],
             "duplicates": [{"layerId": 8, "source": "Btn-Play", "match": "exact", "similarity": None, "placed": box}],
             "texts": [{"string": "a|b"}],
             "skipped": [{"category": "rule", "name": "Ref", "layerId": 9}, {"category": "fx", "name": "Glow", "layerId": 10, "reason": "soft"}]}
        path = os.path.join(tempfile.mkdtemp(), "b.md")
        with open(B.write(path, m, ["s-1.png"], None), encoding="utf-8") as f:
            text = f.read()
        for want in ("| 1 | Btn-Play | 7 | box | sliced3 | 30x40 at 1,2 | 64 |", "id:8", "check me", '"a/b"', "ignored by a rule (1): Ref id:9", "fx: Glow id:10"):
            self.assertIn(want, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
