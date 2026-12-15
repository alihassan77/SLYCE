"""SLYCE plan brief: a short Markdown digest of tree.json + plan.json for the planner agent.

tree.json is long (every layer with every field; 137 KB for a 34-layer popup), and an agent pays for every token
of it on every later step. The brief keeps what planning needs, one line per layer: id, kind, visibility, size,
smart-object source size and scale (headroom), effects, text, colours, hidden layers inside smart objects, the
draft plan's elements and parts, copies of one smart object (reuse hints) and what the scripts skip and why.
Each fact appears once: hidden and empty layers are in the layer list, the skip list only adds their sheet numbers.
"""
import os
import re

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOUSE_RULES = os.path.join(SKILL, "reference", "house_rules.md")
GLOSSARY = "slyce_glossary.md"   # a game's naming words, written by Ali; looked up next to the PSD and 3 folders up

DEEP = 1          # smart-object contents shown this many levels deep (hidden layers below are always named)
MANY = 12         # a group inside a smart object with more children than this is summarised


def _wh(b):
    return "%dx%d" % (b.get("width", 0), b.get("height", 0)) if b else "?"


def _at(l):
    b = l.get("bounds") or {}
    return " at %d,%d" % (b.get("x", 0), b.get("y", 0)) if l.get("visible", True) and b.get("width") and b.get("height") else ""


def _fx(e):
    """An effect's type; a coloured drop shadow with its colour (the house rule treats it apart from a black one)."""
    if not isinstance(e, dict):
        return str(e)
    p = e.get("params") or {}
    c = p.get("color")
    if e.get("type") == "dropShadow" and isinstance(c, str) and c.upper() not in ("#000000", "#000"):
        return "dropShadow %s" % c
    return e.get("type")


def _layer_line(l, at=True):
    bits = [l["kind"]]
    if not l.get("visible", True):
        bits.append("HIDDEN")
    if l.get("opacity", 100) != 100:
        bits.append("opacity %d" % l["opacity"])
    if l.get("clipped"):
        bits.append("clipped")
    if l.get("blendMode") not in (None, "normal", "passThrough"):
        bits.append(l["blendMode"])
    if l.get("hasMask"):
        bits.append("masked")
    if l.get("fillOpacity", 100) not in (None, 100):
        bits.append("fill opacity %d" % l["fillOpacity"])
    bits.append(_wh(l.get("bounds")) + (_at(l) if at else ""))
    so = l.get("smartObject") or {}
    t = so.get("transform") or {}
    if t:
        s = max(t.get("scaleX", 1), t.get("scaleY", 1))
        bits.append("SO source %dx%d placed x%.2f%s%s" % (t.get("sourceWidth", 0), t.get("sourceHeight", 0), s,
                                                         " rot %g" % t["rotation"] if t.get("rotation") else "",
                                                         " flipped" if t.get("flipped") else ""))
        f = (so.get("source") or {}).get("file")
        if f and _base(os.path.splitext(f)[0]) != _base(l["name"]):   # not when it only repeats the layer name
            bits.append("file %s" % f)
    fx = [_fx(e) for e in l.get("effects") or []]
    fx = [f for f in fx if f]
    if fx:
        bits.append("fx " + ",".join(fx))
    adj = l.get("adjustment") or {}
    if adj.get("color"):
        bits.append("fill " + adj["color"])
    sh = l.get("shape") or {}
    r = sh.get("radii")
    if isinstance(r, dict) and r:
        v = [round(r.get(k) or 0, 1) for k in ("topLeft", "topRight", "bottomRight", "bottomLeft")]
        bits.append("radius %g" % v[0] if len(set(v)) == 1 else "radii %s" % "/".join("%g" % x for x in v))
    elif r:
        bits.append("radii %s" % r)
    tx = l.get("text") or {}
    if tx:
        s = (tx.get("string") or "").replace("\n", " ")
        bits.append('text "%s"' % (s[:40] + ("..." if len(s) > 40 else "")))
    return "id:%d %s [%s]" % (l["id"], l["name"], ", ".join(bits))


def _base(name):
    """A layer name without Photoshop's ` copy 2` and case: copies of one thing compare equal."""
    return re.sub(r"\s+copy(\s*\d+)?\s*$", "", name.strip(), flags=re.I).lower()


def _contents(lines, contents, indent):
    kids = {}
    for c in contents:
        kids.setdefault(c.get("parentId"), []).append(c)

    def walk(pid, depth):
        items = kids.get(pid) or []
        if not items:
            return
        if depth > DEEP or len(items) > MANY:
            # Every hidden layer below, at any depth (states for `states`), by id and name.
            hidden, stack, n = [], list(items), 0
            while stack:
                c = stack.pop(0)
                n += 1
                if not c.get("ownVisible", c.get("visible", True)):
                    hidden.append(c)
                stack.extend(kids.get(c["id"]) or [])
            lines.append("%s- (%d layers%s)" % ("  " * (indent + depth), n,
                                                 ", hidden: " + ", ".join("#%d %s" % (c["id"], c["name"]) for c in hidden) if hidden else ""))
            return
        for c in items:
            vis = "" if c.get("visible", True) else " HIDDEN"
            lines.append("%s- #%d %s [%s%s, %s]" % ("  " * (indent + depth), c["id"], c["name"], c["kind"], vis, _wh(c.get("bounds"))))
            walk(c["id"], depth + 1)
    walk(None, 0)


def write(path, tree, plan, psd_name, hidden_sheet=None, psd_path=None):
    layers = tree.get("layers") or []
    doc = tree.get("document") or {}
    lines = ["# Plan brief: %s" % psd_name, "",
             "Document %sx%s, %d layers%s. Read this instead of tree.json; open tree.json only for a field not here." % (
                 doc.get("width"), doc.get("height"), len(layers),
                 ", artboards: " + ", ".join(a["name"] for a in plan.get("artboards") or []) if plan.get("artboards") else ""),
             "Inside smart objects, `#n` is the layer's id in the smart object's own document (for `states`, `parts`), "
             "not an `id:` pattern of this PSD.",
             "", "## Draft plan (numbers match the plan_sheet pages; 36 per page)", "",
             "| # | id | name | role | kind | placed | notes |", "|---|---|---|---|---|---|---|"]
    for i, el in enumerate(plan.get("elements") or [], 1):
        notes = list(el.get("notes") or [])
        if el.get("mergeWith"):
            notes.append("merged " + ", ".join("id:%d" % m["layerId"] for m in el["mergeWith"]))
        if el.get("reuse"):
            notes.append("reuse " + el["reuse"])
        lines.append("| %d | %d | %s | %s | %s | %s | %s |" % (i, el["layerId"], el["name"], el["role"], el["kind"],
                                                             _wh(el.get("bounds")), "; ".join(notes).replace("|", "/")))
        for p in el.get("parts") or []:
            lines.append("|  |  | part %s (%s) |  |  | %s |  |" % (p["name"], p.get("partName", ""), _wh(p.get("bounds"))))

    lines += ["", "## Layers (top first; HIDDEN = not visible)", ""]
    by_parent = {}
    for l in layers:
        by_parent.setdefault(l.get("parentId"), []).append(l)

    def leaf_key(l):
        # Sibling copies that say the same thing (same name but for " copy N", same kind, size, look) share a line.
        if by_parent.get(l["id"]) or (l.get("smartObject") or {}).get("contents"):
            return None
        line = _layer_line(dict(l, id=0, name=_base(l["name"])), at=False)
        return line

    def walk(pid, depth):
        kids = sorted(by_parent.get(pid) or [], key=lambda x: x.get("order", 0))
        i = 0
        while i < len(kids):
            l = kids[i]
            key = leaf_key(l)
            run = [l]
            while key is not None and i + len(run) < len(kids) and leaf_key(kids[i + len(run)]) == key:
                run.append(kids[i + len(run)])
            if len(run) > 1:
                ids = ",".join(str(x["id"]) for x in run)
                lines.append("%s- %s" % ("  " * depth, _layer_line(l, at=False).replace("id:%d " % l["id"], "id:%s (%d copies%s) " % (
                    ids, len(run), "," + ";".join(_at(x) for x in run) if _at(l) else ""), 1)))
                i += len(run)
                continue
            lines.append("%s- %s" % ("  " * depth, _layer_line(l)))
            so = l.get("smartObject") or {}
            if so.get("contents"):
                _contents(lines, so["contents"], depth + 1)
            walk(l["id"], depth + 1)
            i += 1
    walk(None, 0)

    placed = {}
    for l in layers:
        pid = (l.get("smartObject") or {}).get("placedId")
        if pid:
            placed.setdefault(pid, []).append(l)
    copies = [v for v in placed.values() if len(v) > 1]
    if copies:
        lines += ["", "## Copies of one smart object (same source: reuse candidates)", ""]
        for v in copies:
            lines.append("- " + ", ".join("id:%d %s (%s%s)" % (l["id"], l["name"], _wh(l.get("bounds")),
                                                                "" if l.get("visible", True) else ", hidden") for l in v))

    if plan.get("texts"):
        lines += ["", "## Texts (TextMeshPro)", ""]
        for t in plan["texts"]:
            run = (t.get("runs") or [{}])[0]
            lines.append('- id:%d "%s" %s %spx %s' % (t["layerId"], (t.get("string") or "").replace("\n", " ")[:60],
                                                      run.get("font", ""), round(run.get("sizePx") or 0), run.get("color", "")))

    hidden_sheet = hidden_sheet or {}
    lines += ["", "## Skipped by the scripts", ""]
    skipped = [s for s in plan.get("skipped") or [] if s.get("category") != "text"]
    # Hidden and empty layers are already in the layer list above (HIDDEN, 0x0): only their ids here, and for
    # hidden ones the plan-sheet number they are drawn at (shown), not their paths again.
    hidden = [s for s in skipped if s.get("category") == "hidden"]
    if hidden:
        lines.append("- hidden (%d; drawn shown on the plan sheet, sheet # after the arrow): %s" % (len(hidden), ", ".join(
            "id:%s" % s.get("layerId") + (" > #%d" % hidden_sheet[s.get("layerId")] if s.get("layerId") in hidden_sheet else "")
            for s in hidden)))
    empty = [s for s in skipped if s.get("category") == "empty"]
    if empty:
        lines.append("- empty (%d): %s" % (len(empty), ", ".join("id:%s" % s.get("layerId") for s in empty)))
    rest = [s for s in skipped if s.get("category") not in ("hidden", "empty")]
    if rest:
        lines += ["", "| id | path | category | reason |", "|---|---|---|---|"]
    for s in rest:
        lines.append("| %s | %s | %s | %s |" % (s.get("layerId"), (s.get("path") or s.get("name") or ""),
                                               s.get("category"), (s.get("reason") or "").replace("|", "/")))
    if plan.get("warnings"):
        lines += ["", "## Warnings", ""] + ["- " + w for w in plan["warnings"]]
    gl = find_glossary(psd_path)
    if gl:
        with open(gl, encoding="utf-8") as f:
            lines += ["", "## Glossary (%s): name sprites with these words" % gl, ""] + f.read().strip().splitlines()
    sections = house_sections()
    if sections:
        lines += ["", "## Before you hand over", "",
                  "Settle each house_rules.md section for this PSD (a rule, a note or n/a): " + "; ".join(sections) + "."]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def house_sections(path=HOUSE_RULES):
    """The numbered section titles of house_rules.md (`1 Reading a mock PSD`, ...): the planner reads the rules
    themselves in full; the brief only reminds it to settle every section."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return ["%s %s" % m.groups() for m in (re.match(r"## (\d+)\. (.+?)\s*$", line) for line in f) if m]


def find_glossary(psd_path):
    """The nearest slyce_glossary.md: in the PSD's folder or up to 3 folders above it."""
    if not psd_path:
        return None
    d = os.path.dirname(os.path.abspath(psd_path))
    for _ in range(4):
        p = os.path.join(d, GLOSSARY)
        if os.path.exists(p):
            return p
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return None
