"""SLYCE snapshots: a single raster layer that is a whole UI section flattened into one picture (a screenshot pasted
in from the game to build new parts around) is reference only and is skipped; a raster that is one object (an icon,
a ribbon, painted art of any size) is exported. Decided from the layer's own thumbnail, never from its size or name
(Ali, Leaderboard). When in doubt: export.

  A  one object (its own shading, outline, decoration)           -> export
  B  only baked letters (lettering)                               -> export
  C  a box / bar / panel holding objects plus baked UI text        -> snapshot
  D  a box holding 3+ objects side by side, or 3+ similar solid   -> snapshot
     objects apart from each other
  E  things overlapping into one picture (one silhouette)         -> export
  F  anything else (a box with one or two features, 2 objects)    -> export

Only for a pixel layer or a smart object whose contents are one pixel layer; never inside the background. Rule
`keep` exports a snapshot anyway; `ignore` still works.
"""
import os

import slyce_png as P

BOX_FILL = 0.80      # the main shape fills this much of its bounding box: a box, bar or panel
BODY_FLAT = 0.55     # this much of the box is plain body colour (per row): UI, not a painting
DIFFERS = 60         # a pixel differs from the body by more than this (any channel): part of an object on it
OBJECT_SHARE = 0.02  # a separate shape counts as an object at this share of the visible pixels


def candidates(tree):
    """Visible layers that are one raster: pixel layers and smart objects holding one pixel layer."""
    out = []
    for l in tree.get("layers") or []:
        so = l.get("smartObject") or {}
        inside = [c for c in so.get("contents") or [] if c.get("kind") != "group"]
        single = l["kind"] == "smartObject" and len(inside) == 1 and inside[0].get("kind") == "pixel"
        if (l["kind"] == "pixel" or single) and l.get("visible") and l.get("thumb"):
            out.append(l)
    return out


def find(tree, run):
    """{layerId: reason} for every snapshot in the tree, from the run's thumbnails."""
    found = {}
    for l in candidates(tree):
        path = os.path.join(run, l["thumb"])
        if not os.path.exists(path):
            continue
        verdict, why = classify(P.read_png(path))
        if verdict == "snapshot":
            found[l["id"]] = why
    return found


def _components(mask, w, h):
    seen = bytearray(w * h)
    out = []
    for s in range(w * h):
        if not mask[s] or seen[s]:
            continue
        stack, pts = [s], []
        seen[s] = 1
        while stack:
            i = stack.pop()
            pts.append(i)
            x, y = i % w, i // w
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        j = ny * w + nx
                        if mask[j] and not seen[j]:
                            seen[j] = 1
                            stack.append(j)
        xs = [i % w for i in pts]
        ys = [i // w for i in pts]
        out.append({"n": len(pts), "x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys), "px": pts})
    return out


def _opaque(c, p):
    """A solid object: most of it opaque (soft dots, faint rings and glows are effects, not pieces)."""
    return sum(1 for i in c["px"] if p[i * 4 + 3] >= 250) >= 0.6 * c["n"]


def _word(shapes):
    """Baked text: 4+ shapes of one height in a row, close together, of varied widths (letters; identical
    stripes are a pattern, not text)."""
    shapes = sorted(shapes, key=lambda d: d["x0"])
    for k in range(len(shapes)):
        line = [shapes[k]]
        for d in shapes[k + 1:]:
            a = line[-1]
            hm = max(1, a["y1"] - a["y0"] + 1)
            if abs((a["y0"] + a["y1"]) - (d["y0"] + d["y1"])) <= hm and 0 <= d["x0"] - a["x1"] <= 1.2 * hm and \
                    0.6 <= (d["y1"] - d["y0"] + 1) / float(hm) <= 1.6:
                line.append(d)
        if len(line) >= 4:
            ws = [d["x1"] - d["x0"] + 1 for d in line]
            mean = sum(ws) / float(len(ws))
            if (sum((x - mean) ** 2 for x in ws) / len(ws)) ** 0.5 / mean >= 0.2:
                return True
    return False


def _letters_in_a_row(shapes):
    """Shapes of one height side by side with tight gaps: a word drawn as separate letters (lettering)."""
    if len(shapes) < 3:
        return False
    shapes = sorted(shapes, key=lambda d: d["x0"])
    hs = sorted(d["y1"] - d["y0"] + 1 for d in shapes)
    hm = hs[len(hs) // 2]
    run = 1
    for a, b in zip(shapes, shapes[1:]):
        if abs((a["y0"] + a["y1"]) - (b["y0"] + b["y1"])) / 2.0 <= 0.5 * hm and b["x0"] - a["x1"] <= 0.35 * hm:
            run += 1
            if run >= 3:
                return True
        else:
            run = 1
    return False


def classify(img):
    """("snapshot" | "export", reason) for one raster's thumbnail."""
    w, h, p = img.w, img.h, img.px
    mask = [p[i * 4 + 3] >= 128 for i in range(w * h)]
    vis = sum(mask) or 1
    shapes = sorted((c for c in _components(mask, w, h) if c["n"] >= OBJECT_SHARE * vis), key=lambda c: -c["n"])
    if not shapes:
        return "export", "nothing solid"
    main = shapes[0]
    bw, bh = main["x1"] - main["x0"] + 1, main["y1"] - main["y0"] + 1
    if main["n"] / float(bw * bh) >= BOX_FILL:
        # The body colour of each row (its median), so a gradient body still reads as plain body.
        rows = {}
        for i in main["px"]:
            rows.setdefault(i // w, []).append(i)
        body = {}
        for y, ids in rows.items():
            m = sorted(ids, key=lambda i: p[i * 4] + p[i * 4 + 1] + p[i * 4 + 2])[len(ids) // 2]
            body[y] = (p[m * 4], p[m * 4 + 1], p[m * 4 + 2])

        def diff(i):
            b = body[i // w]
            return max(abs(p[i * 4] - b[0]), abs(p[i * 4 + 1] - b[1]), abs(p[i * 4 + 2] - b[2]))
        if sum(1 for i in main["px"] if diff(i) <= 40) < BODY_FLAT * main["n"]:
            return "export", "one painted picture (A/E)"
        # Objects side by side: what differs from the body, projected onto the box's long axis; each run of
        # columns crossing a real object (not a speck), between runs of plain body, is one object.
        horiz = bw >= bh
        long_side, short_side = (bw, bh) if horiz else (bh, bw)
        inset = max(1, int(0.10 * short_side))
        profile = [0] * long_side
        for i in main["px"]:
            x, y = i % w, i // w
            if main["x0"] + inset <= x <= main["x1"] - inset and main["y0"] + inset <= y <= main["y1"] - inset \
                    and diff(i) > DIFFERS:
                profile[(x - main["x0"]) if horiz else (y - main["y0"])] += 1
        need = max(1, int(0.08 * short_side))
        runs, cur = [], 0
        for v in profile + [0]:
            if v >= need:
                cur += 1
            else:
                if cur:
                    runs.append(cur)
                cur = 0
        objects = len([r for r in runs if r >= max(2, 0.03 * long_side)]) + len([c for c in shapes[1:] if _opaque(c, p)])
        on_body = [False] * (w * h)
        for i in main["px"]:
            on_body[i] = diff(i) > DIFFERS
        marks = _components(on_body, w, h)
        text = _word([d for d in marks if d["n"] >= 3 and d["y1"] - d["y0"] + 1 <= 0.3 * short_side])
        if objects >= 3:
            return "snapshot", "a box holding %d objects side by side (D)" % objects
        if objects >= 1 and text:
            return "snapshot", "a box holding objects and baked text (C)"
        return "export", "a box with %d feature(s)%s (A/F)" % (objects, " and text" if text else "")
    solid = [c for c in shapes if _opaque(c, p)]
    if len(solid) >= 3:
        areas = sorted(c["n"] for c in solid)
        mid = areas[len(areas) // 2]
        similar = [c for c in solid if mid / 3.0 <= c["n"] <= mid * 3.0]
        if len(similar) >= 3 and not _letters_in_a_row(similar):
            return "snapshot", "%d similar separate objects (D)" % len(similar)
    return "export", "one object or one picture (A/B/E/F)"
