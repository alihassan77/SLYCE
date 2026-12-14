"""SLYCE contact sheets: numbered grids of images that the planner and reviewer agents can look at in one go.

Each cell shows one image on a checkerboard with its number in the top-left corner; the matching JSON lists
what each number is (name, role, treatment, path). Pure Python (a tiny built-in digit font).
"""
import glob
import json
import os
import re

import slyce_imaging as I
import slyce_png as P

# 3x5 digits, one string of 15 bits per digit (rows top to bottom).
DIGITS = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001111",
}


def _rect(img, x, y, w, h, rgba):
    for yy in range(max(0, y), min(img.h, y + h)):
        o = (yy * img.w + max(0, x)) * 4
        for xx in range(max(0, x), min(img.w, x + w)):
            img.px[o:o + 4] = rgba
            o += 4


def _label(img, x, y, text, scale=3):
    w = len(text) * 4 * scale + scale
    _rect(img, x, y, w, 5 * scale + 2 * scale, bytes((20, 20, 20, 230)))
    cx = x + scale
    for ch in text:
        bits = DIGITS.get(ch)
        if bits:
            for r in range(5):
                for c in range(3):
                    if bits[r * 3 + c] == "1":
                        _rect(img, cx + c * scale, y + scale + r * scale, scale, scale, bytes((255, 220, 60, 255)))
        cx += 4 * scale


PAGE = 6   # cells per row and per column: one page is 6 x 6 = 36 images


def make_sheet(items, path, cell=128, cols=PAGE, rows=PAGE):
    """items: list of (Img or None, info dict). path: `<dir>/<name>.png`. Writes numbered pages
    `<name>-1.png`, `<name>-2.png`, ... (36 images each; numbers run on across pages, so number 37 is the first
    image of page 2) and one index `<name>.json` listing each number with its page and info.
    Returns the list of page paths."""
    base = path[:-4] if path.lower().endswith(".png") else path
    per = cols * rows
    pages = []
    index = []
    for start in range(0, max(1, len(items)), per):
        chunk = items[start:start + per]
        n_rows = max(1, (len(chunk) + cols - 1) // cols)
        sheet = P.Img(cols * cell, n_rows * cell)
        for y in range(sheet.h):
            row = bytearray()
            for x in range(sheet.w):
                v = 150 if ((x // 12) + (y // 12)) % 2 else 110
                row += bytes((v, v, v, 255))
            o = y * sheet.w * 4
            sheet.px[o:o + len(row)] = row
        page = len(pages) + 1
        for i, (img, info) in enumerate(chunk):
            cx, cy = (i % cols) * cell, (i // cols) * cell
            _rect(sheet, cx, cy, cell, 1, bytes((60, 60, 60, 255)))
            _rect(sheet, cx, cy, 1, cell, bytes((60, 60, 60, 255)))
            if img is not None:
                f = min(1.0, (cell - 8) / float(img.w), (cell - 8) / float(img.h))
                if f < 1:
                    img = P.resize_area(img, max(1, int(img.w * f)), max(1, int(img.h * f)))
                I.alpha_over(sheet, img, cx + (cell - img.w) // 2, cy + (cell - img.h) // 2)
            _label(sheet, cx + 3, cy + 3, str(start + i + 1), scale=2)
            entry = {"n": start + i + 1, "page": page}
            entry.update(info)
            index.append(entry)
        pages.append("%s-%d.png" % (base, page))
        P.write_png(pages[-1], sheet)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({"pages": [os.path.basename(p) for p in pages], "perPage": per, "items": index}, f, indent=1)
    # Leftovers of earlier runs: the one-image sheet of older versions and pages beyond this run's count.
    keep = set(os.path.normcase(os.path.abspath(p)) for p in pages)
    for old in glob.glob(glob.escape(base) + "-*.png") + [base + ".png", base + ".png.json"]:
        if os.path.normcase(os.path.abspath(old)) in keep or not os.path.exists(old):
            continue
        if re.match(r"^(-\d+\.png|\.png|\.png\.json)$", os.path.basename(old)[len(os.path.basename(base)):]):
            os.remove(old)
    return pages
