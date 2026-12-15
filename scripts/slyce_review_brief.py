"""SLYCE review brief: a short Markdown digest of manifest.json for the reviewer agent.

manifest.json holds every field of every element; the reviewer needs one line per sprite, the links, the skips and
what the scripts could not judge. One file to read instead of several scripts over the manifest.
"""
import os


def _p(b):
    return "%dx%d at %d,%d" % (b.get("width", 0), b.get("height", 0), b.get("x", 0), b.get("y", 0)) if b else "?"


def _cell(v):
    return str(v).replace("|", "/").replace("\n", " ")


def write(path, manifest, sheets, composite):
    m = manifest
    v = m.get("verify") or {}
    flags = {}
    for s in m.get("sprites") or []:
        if s.get("scale") and abs(s["scale"] - 1.0) > 0.001:
            flags.setdefault(s["name"], []).append("scale %.2f" % s["scale"])
        if s.get("rotation"):
            flags.setdefault(s["name"], []).append("rotated %g in Unity" % s["rotation"])
    merged = dict((e["name"], e.get("mergeWith")) for e in m.get("elements") or [] if e.get("mergeWith"))
    lines = ["# Review brief", "",
             "Read this instead of manifest.json; query the manifest only for a field not here.", "",
             "- Review sheets (numbers match the table, 36 per page): " + ", ".join(sheets),
             "- The PSD as Photoshop shows it: " + (composite or "missing"),
             "- Script checks: " + ("pass" if v.get("pass") else "FAIL"), ""]
    for title, rows in (("Issues the scripts found", v.get("issues")), ("Look closely at", v.get("look")), ("Warnings", m.get("warnings"))):
        if rows:
            lines += ["## " + title, ""] + ["- " + r for r in rows] + [""]
    lines += ["## Sprites", "", "| # | name | id | role | kind | placed | texture | notes |", "|---|---|---|---|---|---|---|---|"]
    for i, s in enumerate(m.get("sprites") or [], 1):
        t = s.get("texture") or {}
        notes = list(flags.get(s["name"]) or [])
        if merged.get(s.get("element")):
            notes.append("merged with " + ", ".join(str(x.get("name") if isinstance(x, dict) else x) for x in merged[s["element"]]))
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s |" % (i, s["name"], s.get("layerId"), s.get("role"), s.get("kind"),
                                                                  _p(s.get("placed")), t.get("width"), _cell("; ".join(notes))))
    if m.get("duplicates"):
        lines += ["", "## Placements that reuse a sprite", ""]
        by = {}
        for d in m["duplicates"]:
            by.setdefault(d.get("source"), []).append(d)
        for src in sorted(by, key=str):
            lines.append("- %s: %s" % (src, "; ".join("id:%s %s (%s%s)" % (
                d.get("layerId"), _p(d.get("placed")), d.get("match"),
                "" if d.get("similarity") in (None, 1.0) else " %.3f" % d["similarity"]) for d in by[src])))
    if m.get("tintedFills"):
        lines += ["", "## Tinted fills (no sprite)", ""]
        lines += ["- %s id:%s %s %s %s" % (k["name"], k.get("layerId"), k.get("shape"), k.get("color"), _p(k.get("placed"))) for k in m["tintedFills"]]
    if m.get("gradients"):
        lines += ["", "## Gradients rebuilt in Unity", ""]
        lines += ["- %s id:%s %s" % (g["name"], g.get("layerId"), _p(g.get("placed"))) for g in m["gradients"]]
    if m.get("texts"):
        lines += ["", "## Texts for TextMeshPro (%d)" % len(m["texts"]), "",
                  "; ".join('"%s"' % _cell(t.get("string") or t.get("name") or "")[:40] for t in m["texts"])]
    skipped = [s for s in m.get("skipped") or [] if s.get("category") != "text"]
    if skipped:
        lines += ["", "## Skipped", ""]
        short = ("hidden", "empty", "rule")   # the reason is the category; for rule: ignored by slyce_rules.json
        for cat in short:
            rows = [s for s in skipped if s.get("category") == cat]
            if rows:
                lines.append("- %s (%d): %s" % ("ignored by a rule" if cat == "rule" else cat, len(rows), ", ".join("%s id:%s" % (_cell(s.get("name")), s.get("layerId")) for s in rows)))
        for s in skipped:
            if s.get("category") not in short:
                b = s.get("bounds") or {}
                lines.append("- %s: %s id:%s%s: %s" % (s.get("category"), _cell(s.get("name")), s.get("layerId"),
                                                      " " + _p(b) if b.get("width") else "", _cell(s.get("reason") or "")[:110]))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path
