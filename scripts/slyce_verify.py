"""SLYCE verify: the mechanical half of the review, run after every process step (and `slyce.py verify`).

Checks what a script can check, so the reviewer agent only spends time on what needs eyes:
- names: FUZIO 10.2 `Role-Variant`, unique, no raw Photoshop names (`Group-3`, `Layer-12`, `Rectangle-4`);
- files: every sprite in the manifest exists, its PNG has the size the manifest says, and no stray PNG is left in
  `Sprites/`;
- sizes: square power-of-two textures within minSize..maxSize, the title at most 512, the background its own size;
- links: every element's sprites, every duplicate's source exist;
- coverage: every visible layer of the PSD is accounted for (an element, part of one, a text or a skip with a reason);
- rules: art never sliced, the same pixels never exported twice, at most one background, nothing upscaled beyond
  headroom, nothing shrunk to fit a size (Ali).
`look` lists what only eyes can judge, so the reviewer opens just those sprites: a heavy downscale, a sprite of one
flat colour (a tinted fill held back?), a glow/shine/sparkle name, a shadow sprite bigger than its object, states of one
item on different canvases.
"""
import os
import re
import struct

NAME_RULE = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$")
GENERIC = re.compile(r"^(group|layer|rectangle|rect|shape|ellipse|image|vector|path|polygon|line|smart-object|untitled)"
                     r"(-?\d+)*(-copy)?(-?\d+)*$", re.I)


def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def verify(out_dir, manifest, plan=None, tree=None, rules=None):
    """Returns {"pass": bool, "issues": [...]}; each issue is one line naming the sprite or layer."""
    def rule(key, default):
        v = rules.get(key) if rules is not None else None
        return default if v is None else v
    issues = []
    min_size, max_size, bg_size = rule("minSize", 32), rule("maxSize", 1024), rule("backgroundSize", 2048)
    sprites = manifest.get("sprites") or []
    names = {}

    # Names.
    for kind, rows in (("sprite", sprites), ("duplicate", manifest.get("duplicates") or [])):
        for r in rows:
            n = r.get("name") or ""
            names.setdefault(n.lower(), []).append(kind)
            if not NAME_RULE.match(n):
                issues.append("name: %s '%s' does not follow Role-Variant (FUZIO 10.2)" % (kind, n))
            base = n.split("-State-")[0]
            if GENERIC.match(base):
                issues.append("name: %s '%s' (id:%s) is a raw Photoshop name: add a rename rule" % (kind, n, r.get("layerId")))
    for n, kinds in names.items():
        if len(kinds) > 1:
            issues.append("name: '%s' is used %d times" % (n, len(kinds)))

    # Files and sizes.
    listed = set()
    for s in sprites:
        rel = s.get("file") or ""
        listed.add(os.path.normcase(os.path.normpath(rel)))
        path = os.path.join(out_dir, rel)
        if not os.path.exists(path):
            issues.append("file: %s is in the manifest but %s is missing" % (s["name"], rel))
            continue
        size = _png_size(path)
        t = s.get("texture") or {}
        if size is None:
            issues.append("file: %s is not a PNG" % rel)
            continue
        w, h = size
        if t and (t.get("width"), t.get("height")) != (w, h):
            issues.append("size: %s is %dx%d on disk but %sx%s in the manifest" % (s["name"], w, h, t.get("width"), t.get("height")))
        role = s.get("role")
        if role == "background":
            if (w, h) != (bg_size, bg_size):
                issues.append("size: background %s is %dx%d, not %dx%d" % (s["name"], w, h, bg_size, bg_size))
            continue
        if s.get("borders") or s.get("slice"):
            continue   # sliced sprites keep their collapsed size
        if w != h or w & (w - 1):
            issues.append("size: %s is %dx%d, not a square power of two" % (s["name"], w, h))
        elif not min_size <= w <= max_size:
            issues.append("size: %s is %d px, outside %d..%d" % (s["name"], w, min_size, max_size))
        if role == "title" and w > 512:
            issues.append("size: title %s is %d px (at most 512)" % (s["name"], w))
    sprites_dir = os.path.join(out_dir, "Sprites")
    for root, _, files in os.walk(sprites_dir):
        for f in files:
            if f.lower().endswith(".png"):
                rel = os.path.relpath(os.path.join(root, f), out_dir)
                if os.path.normcase(os.path.normpath(rel)) not in listed:
                    issues.append("file: %s is not in the manifest (left from an earlier run? use --clean)" % rel.replace("\\", "/"))

    # Links.
    sprite_names = set(s["name"] for s in sprites)
    element_names = set(e["name"] for e in manifest.get("elements") or [])
    for e in manifest.get("elements") or []:
        for n in e.get("sprites") or []:
            if n not in sprite_names:
                issues.append("link: element %s lists sprite %s, which is not exported" % (e["name"], n))
    for d in manifest.get("duplicates") or []:
        if d.get("sourceExport"):
            continue
        if d.get("source") not in sprite_names and d.get("source") not in element_names:
            issues.append("link: duplicate %s reuses %s, which is not exported" % (d["name"], d.get("source")))

    # Coverage: every visible layer is accounted for.
    if plan and tree:
        layers = dict((l["id"], l) for l in tree.get("layers") or [])
        seen = set()
        for el in plan.get("elements") or []:
            seen.update(el.get("layerIds") or [])
            seen.update(h if isinstance(h, int) else h.get("id", h.get("layerId")) for h in el.get("hide") or [])
            seen.update(m["layerId"] for m in el.get("mergeWith") or [])
        for group in ("skipped", "texts", "tintedFills", "gradients"):
            for r in manifest.get(group) or []:
                if r.get("layerId") is not None:
                    seen.add(r["layerId"])
        for s in plan.get("skipped") or []:
            seen.add(s.get("layerId"))
        for l in layers.values():
            if not l.get("visible") or l["kind"] == "group":
                continue
            p, ok = l, False
            while p is not None:
                if p["id"] in seen:
                    ok = True
                    break
                p = layers.get(p.get("parentId"))
            if not ok:
                issues.append("coverage: visible layer id:%d '%s' is in no sprite, text or skip" % (l["id"], "/".join(x for x in (l.get("path"), l["name"]) if x)))
    look = []
    _rule_checks(out_dir, manifest, issues, look, max_size)
    return {"pass": not issues, "issues": issues, "look": look}


FX_NAME = re.compile(r"(glow|shine|sparkle|twinkle|particle|flare|lens|bokeh|light-?ray)", re.I)
EXEMPT_SHRINK = ("soft", "headroom", "capped", "family", "background", "maxShrink", "whole's scale", "state")


def _flat_colour(path):
    """True when the sprite is a solid box of one colour (within 6 per channel, most of it opaque): a tinted fill
    could draw it. Soft one-colour shadows are not boxes."""
    try:
        import slyce_png as P
        img = P.read_png(path)
    except Exception:
        return False
    px, first, n, solid = img.px, None, 0, 0
    for i in range(0, len(px), 4 * max(1, len(px) // 4 // 4000)):
        if px[i + 3] < 8:
            continue
        solid += px[i + 3] >= 250
        c = (px[i], px[i + 1], px[i + 2])
        n += 1
        if first is None:
            first = c
        elif max(abs(a - b) for a, b in zip(c, first)) > 6:
            return False
    return n > 0 and solid >= 0.5 * n


def _rule_checks(out_dir, manifest, issues, look, max_size=1024):
    sprites = manifest.get("sprites") or []
    by_name = dict((s["name"], s) for s in sprites)
    ident = lambda s: "%s (id:%s)" % (s["name"], s.get("layerId"))
    digests = {}
    for s in sprites:
        role, sizing = s.get("role"), s.get("sizing") or ""
        notes = " ".join(s.get("notes") or []) + " " + sizing
        if role == "art" and (s.get("borders") or s.get("slice")):
            issues.append("rule: art %s is sliced (art is never sliced): add noSlice id:%s" % (ident(s), s.get("layerId")))
        if s.get("digest") and s.get("purpose") == "main":
            other = digests.setdefault(s["digest"], s)
            if other is not s:
                issues.append("rule: %s has the same pixels as %s: add reuse {\"id:%s\": \"%s\"}"
                              % (ident(s), other["name"], s.get("layerId"), other["name"]))
        scale = s.get("scale") or 1.0
        if scale > 1.001 and "headroom" not in notes and role != "background":
            issues.append("rule: %s is upscaled %.2fx without headroom" % (ident(s), scale))
        over = (s.get("texture") or {}).get("width", 0) >= max_size   # over the size cap: already a warning
        if "downscaled" in sizing and not over and not any(k in notes for k in EXEMPT_SHRINK):
            issues.append("rule: %s is shrunk to fit %s px (art is never shrunk): %s" % (ident(s), (s.get("texture") or {}).get("width"), sizing))
        if scale < 0.5 and role != "background":
            look.append("%s is shown at %.0f%% of its PSD size: check it is not soft" % (ident(s), 100 * scale))
        if FX_NAME.search(s["name"]):
            look.append("%s is named like a glow/shine/particle (rebuilt in engine?): confirm it is art" % ident(s))
        if role == "box" and s.get("purpose") == "main" and _flat_colour(os.path.join(out_dir, s.get("file") or "")):
            look.append("%s is one flat colour: a tinted fill would do (is rule keep holding it back?)" % ident(s))
    if sum(1 for s in sprites if s.get("role") == "background") > 1:
        issues.append("rule: more than one background sprite (%s)" % ", ".join(s["name"] for s in sprites if s.get("role") == "background"))
    els = dict((e["name"], e) for e in manifest.get("elements") or [])
    for e in els.values():
        sh = by_name.get(e.get("shadow") or "")
        own = by_name.get((e.get("sprites") or [None])[0] or "")
        if sh and own and (sh.get("texture") or {}).get("width", 0) > (own.get("texture") or {}).get("width", 0):
            look.append("shadow %s is bigger than its object %s" % (sh["name"], own["name"]))
        states = [by_name[n] for n in e.get("sprites") or [] if n in by_name and by_name[n].get("purpose") == "state"]
        sizes = set((x.get("texture") or {}).get("width") for x in states + ([own] if own and states else []))
        if len(sizes) > 1:
            look.append("states of %s are on different canvases (%s): house rule wants one canvas" % (e["name"], sorted(sizes)))
