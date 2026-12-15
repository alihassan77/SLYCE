#!/usr/bin/env python3
"""Slyce: PSD exporting assets and UI skill by Ali. SLYCE analyses a PSD in Photoshop and exports its UI and 2D art as optimized sprites.
Python standard library only; drives Photoshop over COM (Windows) or AppleScript (macOS).

  python slyce.py check                              Photoshop reachable? version?
  python slyce.py run     --psd <file.psd>           analyse + plan + export + process + review (the usual way)
  python slyce.py redo    --psd <file.psd>           plan + export + process again on the latest analysis
                                                     (after editing slyce_rules.json; no new PSD copy)
  python slyce.py analyse --psd <file.psd>           new run: copy the PSD, read every layer (tree.json, thumbs)
  python slyce.py plan    --psd <file.psd>           plan.json from tree.json + slyce_rules.json
  python slyce.py export  --psd <file.psd> [--full]  render planned elements (unchanged ones come from the cache)
  python slyce.py process --psd <file.psd> [--clean]  sprites, manifest.json, review.html
  python slyce.py test [--psd <file.psd>] [--save|--approve]  re-process exported PSDs without Photoshop, compare with a baseline
                                                     (--clean deletes sprites earlier runs made that are no longer produced)

Output: a folder named after the PSD, next to it (or --out): Sprites/, manifest.json, review.html,
slyce_rules.json, and .slyce/ (runs with the last 3 PSD copies, render cache). The original PSD is only
ever copied, never opened.
"""
import argparse
import glob
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import slyce_plan  # noqa: E402
import slyce_png  # noqa: E402
import slyce_process  # noqa: E402
import slyce_review  # noqa: E402
import slyce_rules  # noqa: E402
import slyce_sheet  # noqa: E402

VERSION = "0.1.0"
SKILL_ROOT = os.path.dirname(HERE)
PS_DIR = os.path.join(SKILL_ROOT, "photoshop")
MIN_PS_MAJOR = 23


_LOG = []   # the open <out>/.slyce/log.txt of this command


def log(msg, detail=False):
    """Progress: every line goes to the command's log file; only stage lines (not detail) reach the screen,
    which is the agent's context."""
    if _LOG:
        _LOG[0].write(msg + "\n")
        _LOG[0].flush()
    if not detail:
        print(msg, file=sys.stderr, flush=True)


def open_log(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    while _LOG:
        _LOG.pop().close()
    _LOG.append(open(path, "w", encoding="utf-8"))
    _LOG[0].write("SLYCE %s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(sys.argv[1:])))
    return path


_NAME_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|'[^']*'|\d+(?:\.\d+)?")


def collapse(lines, limit=15):
    """Messages for the screen, each kind once: lines that differ only in names and numbers become the first
    one plus the other subjects (`... (similar: Booster-Hand, Booster-Shuffle)`). The full list stays in the
    manifest and the log."""
    groups = []
    index = {}
    for line in lines or []:
        subject, _, rest = line.partition(" ")
        key = _NAME_LIKE.sub("#", rest)
        if key not in index:
            index[key] = len(groups)
            groups.append([line, []])
        else:
            groups[index[key]][1].append(subject.rstrip(":"))
    out = []
    for first, others in groups:
        if not others:
            out.append(first)
            continue
        named = len(set(others)) == len(others) and first.partition(" ")[0].rstrip(":") not in others
        if named:
            more = ", ".join(others[:6]) + (" and %d more" % (len(others) - 6) if len(others) > 6 else "")
            out.append("%s (similar: %s)" % (first, more))
        else:
            out.append("%s (+%d more like this)" % (first, len(others)))
    if len(out) > limit:
        out = out[:limit] + ["... %d more kinds: see manifest.json / .slyce/log.txt" % (len(out) - limit)]
    return out


def fwd(p):
    return os.path.abspath(p).replace("\\", "/")


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


# ---------- Photoshop ----------

def _progid():
    if os.environ.get("SLYCE_PS_PROGID"):
        return os.environ["SLYCE_PS_PROGID"]
    try:
        import winreg
        return winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"Photoshop.Application\CurVer") or "Photoshop.Application"
    except Exception:
        return "Photoshop.Application"


def run_jsx(work_dir, step, script, job, timeout):
    """Runs photoshop/<script> with the job in Photoshop; returns its done.json."""
    job = dict(job)
    job["donePath"] = fwd(os.path.join(work_dir, step + "_done.json"))
    job["minMajorVersion"] = MIN_PS_MAJOR
    job_path = os.path.join(work_dir, step + "_job.json")
    write_json(job_path, job)
    if os.path.exists(job["donePath"]):
        os.remove(job["donePath"])
    launcher = os.path.join(work_dir, step + "_launch.jsx")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write("var SL_JOB_PATH = %s;\nvar SL_SCRIPTS = %s;\n$.evalFile(new File(SL_SCRIPTS + %s));\n" % (
            json.dumps(fwd(job_path)), json.dumps(fwd(PS_DIR)), json.dumps("/" + script)))
    if platform.system() == "Windows":
        cmd = ["cscript", "//nologo", "//E:jscript", os.path.join(PS_DIR, "slyce_com.js"), _progid(), os.path.abspath(launcher)]
    elif platform.system() == "Darwin":
        js = "$.evalFile(new File(%s));" % json.dumps(fwd(launcher))
        cmd = ["osascript", "-e", "on run argv", "-e", "with timeout of %d seconds" % timeout,
               "-e", 'tell application id "com.adobe.Photoshop" to do javascript (item 1 of argv)',
               "-e", "end timeout", "-e", "end run", js]
    else:
        raise SystemExit("SLYCE needs Photoshop on Windows or macOS.")
    started = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60)
    except subprocess.TimeoutExpired:
        raise SystemExit("Photoshop did not finish %s within %d seconds (timeout %d + 60). Photoshop may still be "
                         "busy or showing a dialog: check it, then run again (a longer --timeout helps big PSDs)."
                         % (script, timeout + 60, timeout))
    if not os.path.exists(job["donePath"]):
        raise SystemExit("Photoshop did not finish %s (exit %d): %s%s" % (script, proc.returncode, proc.stderr.strip(), proc.stdout.strip()))
    done = read_json(job["donePath"])
    done["seconds"] = round(time.time() - started, 1)
    if done.get("status") != "ok":
        raise SystemExit("Photoshop %s failed: %s" % (script, "; ".join(done.get("errors") or ["unknown error"])))
    return done


# ---------- folders and runs ----------

class Ctx(object):
    def __init__(self, psd, out=None):
        self.psd = os.path.abspath(psd)
        if not os.path.isfile(self.psd):
            raise SystemExit("PSD not found: " + self.psd)
        if not self.psd.lower().endswith((".psd", ".psb")):
            raise SystemExit("Not a .psd/.psb file: " + self.psd)
        self.name = os.path.splitext(os.path.basename(self.psd))[0]
        self.out = os.path.abspath(out) if out else os.path.join(os.path.dirname(self.psd), self.name)
        self.state = os.path.join(self.out, ".slyce")
        self.runs = os.path.join(self.state, "runs")
        self.cache = os.path.join(self.state, "cache")
        self.rules = slyce_rules.load(self.out)

    def run_ids(self):
        if not os.path.isdir(self.runs):
            return []
        return sorted(d for d in os.listdir(self.runs) if os.path.isfile(os.path.join(self.runs, d, "tree.json")))

    def run_dir(self, run_id=None):
        ids = self.run_ids()
        if run_id:
            if run_id not in ids:
                raise SystemExit("No analysed run %s in %s" % (run_id, self.runs))
            return os.path.join(self.runs, run_id)
        if not ids:
            raise SystemExit("No analysed run yet for this PSD: run `analyse` or `run` first.")
        return os.path.join(self.runs, ids[-1])

    def prune(self):
        keep = max(1, int(self.rules.get("keepRuns")))
        dirs = sorted(d for d in os.listdir(self.runs) if os.path.isdir(os.path.join(self.runs, d)))
        removed = []
        for d in dirs[:-keep]:
            shutil.rmtree(os.path.join(self.runs, d), ignore_errors=True)
            removed.append(d)
        return removed + self.prune_copies()

    def prune_copies(self):
        """Only the latest run keeps its PSD copy (Ali: copies add ~280 MB each and nothing after analysis).
        Older runs keep their data (tree.json, thumbnails, plan), so reports and the regression test still work.
        Only SLYCE's own psd_copy files inside .slyce/runs are deleted; the original PSD is never touched."""
        if not os.path.isdir(self.runs):
            return []
        ids = sorted(d for d in os.listdir(self.runs) if os.path.isdir(os.path.join(self.runs, d)))
        removed = []
        for rid in ids[:-1]:
            for f in glob.glob(os.path.join(self.runs, rid, "psd_copy.*")):
                os.remove(f)
                removed.append(os.path.relpath(f, self.out))
        return removed


def unpack_targets(rules):
    """Rule `unpack` for Photoshop: "id:<n>" as the number n, anything else as an exact layer name."""
    out = []
    for p in rules.get("unpack") or []:
        p = str(p).strip()
        out.append(int(p[3:]) if p.lower().startswith("id:") and p[3:].isdigit() else p)
    return out


def content_thumb_ids(ctx):
    """Layer ids the last plan rendered from their smart object's contents (states, headroom)."""
    for rid in reversed(ctx.run_ids()):
        p = os.path.join(ctx.runs, rid, "plan.json")
        if os.path.exists(p):
            return sorted(set(e["layerId"] for e in read_json(p).get("elements") or [] if e.get("states") or e.get("hires")))
    return []


def cmd_analyse(ctx, timeout):
    content_thumbs = content_thumb_ids(ctx)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run = os.path.join(ctx.runs, run_id)
    os.makedirs(os.path.join(run, "thumbs"), exist_ok=True)
    ext = os.path.splitext(ctx.psd)[1].lower()
    copy = os.path.join(run, "psd_copy" + ext)
    log("SLYCE: copying %s" % ctx.psd)
    shutil.copy2(ctx.psd, copy)
    write_json(os.path.join(run, "source.json"), {"psd": ctx.psd, "size": os.path.getsize(ctx.psd),
                                                   "modified": os.path.getmtime(ctx.psd), "slyce": VERSION})
    # Smart objects the last plan rendered from their contents (states, headroom): their hidden layers get
    # thumbnails, so a repaint of one is seen and their renders stay cached across runs.
    removed = ctx.prune()
    log("SLYCE: reading layers in Photoshop (this takes a while on big PSDs)")
    done = run_jsx(run, "read", "slyce_read.jsx", {
        "psdCopy": fwd(copy), "runDir": fwd(run), "treePath": fwd(os.path.join(run, "tree.json")),
        "thumbsDir": fwd(os.path.join(run, "thumbs")), "thumbSize": 256, "documentThumbSize": 1024,
        "compositePath": fwd(os.path.join(run, "composite.png")), "progressPath": fwd(os.path.join(run, "read_progress.json")),
        "unpack": unpack_targets(ctx.rules),
        "contentThumbs": content_thumbs, "textThumbs": bool(ctx.rules.get("title")),
    }, timeout)
    return {"run": run_id, "runDir": run, "layers": done.get("layers"), "seconds": done["seconds"], "phases": done.get("phases"),
            "warnings": done.get("warnings"), "prunedRuns": removed}


def cmd_plan(ctx, run):
    tree = read_json(os.path.join(run, "tree.json"))
    names_path = os.path.join(ctx.state, "names.json")   # each layer's sprite name in the last plan
    remembered = read_json(names_path) if os.path.exists(names_path) else None
    import slyce_snapshot
    plan = slyce_plan.make_plan(tree, ctx.rules, os.path.basename(run), ctx.name, remembered, slyce_snapshot.find(tree, run))
    write_json(os.path.join(run, "plan.json"), plan)
    write_json(names_path, slyce_plan.plan_names(plan))
    # Plan sheet for the planner agent: every planned element's thumbnail (with effects), numbered.
    items = []
    for el in plan["elements"]:
        thumb = os.path.join(run, "thumbs", "%d.png" % el["layerId"])
        img = slyce_png.read_png(thumb) if os.path.exists(thumb) else None
        items.append((img, {"name": el["name"], "role": el["role"], "path": el["path"], "layerId": el["layerId"],
                            "parts": [p["name"] for p in el.get("parts") or []], "hide": len(el.get("hide") or []),
                            "overlays": el.get("overlays"), "notes": el.get("notes")}))
    # Then each hidden layer or group the plan skips (an alternative state?), drawn shown, so the planner sees it.
    by_id = dict((l["id"], l) for l in tree["layers"])
    hidden_n = {}
    for sk in plan["skipped"]:
        l = by_id.get(sk.get("layerId"))
        if sk.get("category") != "hidden" or not l or not l.get("thumb"):
            continue
        thumb = os.path.join(run, l["thumb"])
        if not os.path.exists(thumb):
            continue
        items.append((slyce_png.read_png(thumb), {"name": l["name"], "role": "HIDDEN (not exported)", "path": l["path"],
                                                  "layerId": l["id"], "hidden": True}))
        hidden_n[l["id"]] = len(items)
    sheets = slyce_sheet.make_sheet(items, os.path.join(ctx.state, "plan_sheet.png"))
    import slyce_brief
    brief = slyce_brief.write(os.path.join(ctx.state, "plan_brief.md"), tree, plan, ctx.name, hidden_n, ctx.psd)
    cats = {}
    for s in plan["skipped"]:
        cats[s["category"]] = cats.get(s["category"], 0) + 1
    return {"run": os.path.basename(run), "elements": len(plan["elements"]), "planBrief": brief,
            "parts": sum(len(e["parts"]) for e in plan["elements"]), "texts": len(plan["texts"]),
            "skipped": cats, "hiddenOnSheet": len(hidden_n), "warnings": collapse(plan["warnings"]),
            "sheetsIn": ctx.state, "planSheets": [os.path.basename(p) for p in sheets],
            "documentPreview": os.path.join(run, "thumbs", "_document.png")}


# ---------- export with a render cache ----------

_DIGESTS = {}


def _pixel_digest(path):
    # Photoshop writes timestamps into PNG metadata, so hash the decoded pixels, not the file.
    key = (path, os.path.getmtime(path))
    if key not in _DIGESTS:
        _DIGESTS[key] = slyce_png.read_png(path).digest()
    return _DIGESTS[key]


def _layer_sig(layer, run, inside=False, selective=False):
    """What a render of this layer depends on. inside: the render is drawn from the smart object's contents (a
    state, headroom), where hidden layers may be shown, so their pixels count too (a same-size repaint)."""
    d = dict(layer)
    d.pop("order", None)
    thumb = d.pop("thumb", None)
    so = d.get("smartObject")
    if so and so.get("contents"):
        contents = []
        for c in so["contents"]:
            c = dict(c)
            t = c.pop("thumb", None)
            if inside and t and os.path.exists(os.path.join(run, t)):
                c["_pixels"] = _pixel_digest(os.path.join(run, t))
            elif selective and inside and not c.get("visible") and c.get("kind") != "group":
                # No thumbnail of this hidden layer (analyse makes them only for smart objects the last plan
                # rendered from their contents): a repaint can't be seen, so the render is kept for this run only.
                c["_run"] = os.path.basename(run)
            contents.append(c)
        d["smartObject"] = dict(so, contents=contents)
    comp = d.get("composition")
    if comp:
        d["composition"] = {"type": comp.get("type"), "parts": [dict((k, v) for k, v in p.items() if k != "thumb") for p in comp.get("parts") or []]}
    if thumb and os.path.exists(os.path.join(run, thumb)):
        d["_pixels"] = _pixel_digest(os.path.join(run, thumb))
    return d


def render_specs(plan, tree, run):
    by_id = dict((l["id"], l) for l in tree["layers"])
    children = {}
    for l in tree["layers"]:
        children.setdefault(l["parentId"], []).append(l["id"])

    def members(ids):
        out = []
        stack = list(ids)
        while stack:
            i = stack.pop(0)
            if i in by_id and i not in out:
                out.append(i)
                stack.extend(children.get(i, []))
        return out

    specs = []
    for el in plan["elements"]:
        spec = {"key": el["key"], "layerIds": el["layerIds"], "hide": el["hide"], "variant": el["variant"], "smartObject": None,
                "show": el.get("show") or []}
        if el.get("noShadow"):
            spec["noShadow"] = el["layerId"]          # rendered without its drop shadow (exported on its own)
        if el.get("variant") == "shadow":
            spec["hideEffects"] = el.get("hideEffects") or []
        specs.append((spec, members(el["layerIds"] + el["hide"])))
        # Gradient box candidates: the frame (or style) and the fill renders of the element's own layer.
        for v in el.get("extras") or []:
            spec = {"key": "%s:%s" % (el["key"], v), "layerIds": [el["layerId"]], "hide": [], "variant": v, "smartObject": None}
            specs.append((spec, members([el["layerId"]])))
        if el.get("uprightRender"):
            spec = {"key": el["key"] + ":upright", "layerIds": el["layerIds"], "hide": el["hide"], "variant": el["variant"],
                    "smartObject": None, "show": el.get("show") or [], "upright": el["uprightRender"]}
            specs.append((spec, members(el["layerIds"] + el["hide"])))
        if el.get("hires"):
            spec = {"key": el["key"] + ":hires", "layerIds": [], "hide": [], "variant": "soRender", "smartObject": None,
                    "soRender": el["hires"]}
            specs.append((spec, members([el["layerId"]])))
        for st in el.get("states") or []:
            spec = {"key": st["key"], "layerIds": [], "hide": [], "variant": "soRender", "smartObject": None, "soRender": st["soRender"]}
            specs.append((spec, members([el["layerId"]])))
        for p in el.get("parts") or []:
            if p.get("smartObject"):
                spec = {"key": p["key"], "layerIds": [], "hide": [], "variant": "part", "smartObject": p["smartObject"]}
                specs.append((spec, members([p["smartObject"]["layerId"]])))
            else:
                spec = {"key": p["key"], "layerIds": p["layerIds"], "hide": [], "variant": "part", "smartObject": None}
                specs.append((spec, members(p["layerIds"])))
    doc = tree["document"]
    selective = "contentThumbs" in tree   # analysed with thumbnails of hidden contents only where the last plan needed them
    out = []
    sources = {}
    for spec, ids in specs:
        sig_src = {"spec": dict((k, v) for k, v in spec.items() if k != "key"), "doc": [doc["width"], doc["height"]],
                   "layers": [_layer_sig(by_id[i], run, spec["variant"] == "soRender", selective) for i in ids]}
        spec["sig"] = hashlib.sha1(json.dumps(sig_src, sort_keys=True).encode("utf-8")).hexdigest()[:20]
        # Render each smart object once: a copy that renders exactly like an earlier one (same source, size,
        # turn, look; only moved by whole pixels; wholly on the canvas) reuses that render, moved into place.
        ck = _copy_key(spec, ids, by_id, doc, run)
        if ck is not None:
            src = sources.get(ck[0])
            if src is None:
                sources[ck[0]] = (spec, ck[1])
            else:
                spec["copyOf"] = src[0]["key"]
                spec["offset"] = [ck[1][0] - src[1][0], ck[1][1] - src[1][1]]
        out.append(spec)
    return out


def _copy_key(spec, ids, by_id, doc, run):
    """(key, (x, y)) for a plain render of one smart object whose pixels depend only on its source and look,
    so another layer with the same key renders the same pixels moved by whole pixels; else None."""
    if spec["variant"] != "full" or spec.get("hide") or spec.get("show") or spec.get("upright") or spec.get("noShadow") or len(ids) != 1:
        return None
    if spec["layerIds"] != ids:
        return None
    l = by_id[ids[0]]
    so = l.get("smartObject") or {}
    t = so.get("transform")
    if l["kind"] != "smartObject" or not so.get("placedId") or not t or so.get("nonAffine") or so.get("filters"):
        return None
    if l.get("clipped") or l.get("hasMask") or l.get("hasVectorMask") or l.get("artboard") is not None:
        return None
    b = l.get("boundsWithEffects") or {}
    if b.get("width", 0) <= 0 or b.get("x", 0) < 0 or b.get("y", 0) < 0 or \
            b["x"] + b["width"] > doc["width"] or b["y"] + b["height"] > doc["height"]:
        return None
    c = t["corners"]
    frac = [round(v - math.floor(v), 2) for v in c[:2]]
    look = {"placedId": so["placedId"], "frac": frac, "size": [round(c[2] - c[0], 2), round(c[7] - c[1], 2)],
            "t": dict((k, t.get(k)) for k in ("sourceWidth", "sourceHeight", "scaleX", "scaleY", "rotation", "flipped",
                                               "unrotatedWidth", "unrotatedHeight")),
            "rel": [round(c[i] - c[i % 2], 2) for i in range(8)],
            "bounds": [b["width"], b["height"], b["x"] - math.floor(c[0]), b["y"] - math.floor(c[1])],
            "layer": dict((k, l.get(k)) for k in ("opacity", "fillOpacity", "blendMode", "effects", "shape"))}
    # The thumbnail (with effects) must match too: it catches what the tree doesn't describe.
    thumb = l.get("thumb")
    if thumb and os.path.exists(os.path.join(run, thumb)):
        look["pixels"] = _pixel_digest(os.path.join(run, thumb))
    elif "filters" not in so:
        return None
    return json.dumps(look, sort_keys=True), (b["x"], b["y"])


def cmd_export(ctx, run, full, timeout):
    plan = read_json(os.path.join(run, "plan.json"))
    tree = read_json(os.path.join(run, "tree.json"))
    os.makedirs(ctx.cache, exist_ok=True)
    adopt_cache(ctx.cache)
    specs = render_specs(plan, tree, run)
    ext = os.path.splitext(ctx.psd)[1].lower()
    todo = []
    for s in specs:
        png = os.path.join(ctx.cache, s["sig"] + ".png")
        meta = os.path.join(ctx.cache, s["sig"] + ".json")
        if s.get("copyOf"):
            continue  # a smart object copy: its source's render, moved (see cached_renders)
        if full or cache_meta(ctx.cache, s["sig"]) is None:
            job_el = {"key": s["key"], "file": fwd(png), "layerIds": s["layerIds"], "hide": s["hide"], "variant": s["variant"],
                      "show": s.get("show") or []}
            if s["smartObject"]:
                job_el["smartObject"] = s["smartObject"]
            if s.get("soRender"):
                job_el["soRender"] = s["soRender"]
            if s.get("upright"):
                job_el["upright"] = s["upright"]
            if s.get("noShadow"):
                job_el["noShadow"] = s["noShadow"]
            if s.get("variant") == "shadow":
                job_el["hideEffects"] = s.get("hideEffects") or []
            todo.append(job_el)
    done = None
    if todo:
        if not os.path.exists(os.path.join(run, "psd_copy" + ext)):
            raise SystemExit("This run's PSD copy was removed (only the latest run keeps one): run `analyse` (or `run`) for a fresh copy.")
        log("SLYCE: rendering %d of %d elements in Photoshop (%d unchanged, from cache)" % (len(todo), len(specs), len(specs) - len(todo)))
        done = run_jsx(run, "export", "slyce_export.jsx", {
            "psdCopy": fwd(os.path.join(run, "psd_copy" + ext)), "runDir": fwd(run), "elements": todo,
            "logPath": fwd(os.path.join(run, "export_log.json")),
            "unpack": [u["id"] for u in tree.get("unpacked") or [] if u.get("status") == "ok"],
            "unpackSignature": tree.get("unpackSignature"),
        }, timeout)
        for item in read_json(os.path.join(run, "export_log.json"))["items"]:
            sig = os.path.splitext(os.path.basename(item["file"]))[0]
            if item["status"] == "ok":
                write_json(os.path.join(ctx.cache, sig + ".json"), {"bounds": item["bounds"], "scripts": scripts_sig()})
            else:
                write_json(os.path.join(run, "render_error_%s.json" % item["key"].replace(".", "_").replace(":", "_")), item)
    renders, errors = cached_renders(specs, ctx.cache, run)
    write_json(os.path.join(run, "renders.json"), renders)
    _prune_cache(ctx)
    copies = sum(1 for s in specs if s.get("copyOf"))
    return {"run": os.path.basename(run), "renders": len(specs), "rendered": len(todo), "copies": copies,
            "fromCache": len(specs) - len(todo) - copies, "seconds": done["seconds"] if done else 0, "errors": collapse(errors)}


# The Photoshop code that draws renders. Changing it makes every cached render stale: each cache entry records
# the fingerprint of the scripts that drew it (entries from before this existed: <cache>/_scripts.txt).
RENDER_SCRIPTS = ("slyce_export.jsx", "slyce_common.jsx", "json2.jsx")
_SCRIPTS_SIG = []


def scripts_sig():
    if not _SCRIPTS_SIG:
        h = hashlib.sha1()
        for name in RENDER_SCRIPTS:
            with open(os.path.join(PS_DIR, name), "rb") as f:
                h.update(f.read().replace(b"\r\n", b"\n"))
        _SCRIPTS_SIG.append(h.hexdigest()[:20])
    return _SCRIPTS_SIG[0]


def _legacy_stamp(cache):
    p = os.path.join(cache, "_scripts.txt")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return f.read().strip()
    return None


def adopt_cache(cache):
    """Cache entries made before renders recorded their scripts were drawn by the scripts present when this
    first runs; remember that, so a later script change makes them stale too."""
    if os.path.isdir(cache) and _legacy_stamp(cache) is None:
        with open(os.path.join(cache, "_scripts.txt"), "w", encoding="utf-8") as f:
            f.write(scripts_sig())


def cache_meta(cache, sig):
    """The cached render's meta (bounds) when it exists and was drawn by today's Photoshop scripts, else None."""
    meta, png = os.path.join(cache, sig + ".json"), os.path.join(cache, sig + ".png")
    if not (os.path.exists(meta) and os.path.exists(png)):
        return None
    m = read_json(meta)
    drawn_by = m.get("scripts") or _legacy_stamp(cache) or scripts_sig()
    return m if drawn_by == scripts_sig() else None


def cached_renders(specs, cache, run=None):
    """renders.json entries from the render cache. A smart object copy (spec copyOf) takes its source's render,
    moved by the copy's offset. Returns (renders, errors)."""
    renders, errors = {}, []
    for s in specs:
        meta = os.path.join(cache, s["sig"] + ".json")
        png = os.path.join(cache, s["sig"] + ".png")
        if s.get("copyOf"):
            src = renders.get(s["copyOf"]) or {}
            if src.get("bounds"):
                b = dict(src["bounds"])
                b["x"] += s["offset"][0]
                b["y"] += s["offset"][1]
                renders[s["key"]] = {"file": src["file"], "bounds": b, "sig": src["sig"], "copyOf": s["copyOf"]}
                continue
            err = "its source %s was not rendered" % s["copyOf"]
        elif cache_meta(cache, s["sig"]) is not None:
            renders[s["key"]] = {"file": png, "bounds": read_json(meta)["bounds"], "sig": s["sig"]}
            continue
        else:
            err_path = os.path.join(run, "render_error_%s.json" % s["key"].replace(".", "_").replace(":", "_")) if run else ""
            err = read_json(err_path)["error"] if err_path and os.path.exists(err_path) else "not rendered"
        renders[s["key"]] = {"error": err, "sig": s["sig"]}
        errors.append("%s: %s" % (s["key"], err))
    return renders, errors


def _prune_cache(ctx):
    used = set()
    for rid in os.listdir(ctx.runs):
        rp = os.path.join(ctx.runs, rid, "renders.json")
        if os.path.exists(rp):
            used.update(r["sig"] for r in read_json(rp).values())
    for f in glob.glob(os.path.join(ctx.cache, "*")):
        if os.path.basename(f).startswith("_"):
            continue   # the cache's own notes (_scripts.txt)
        if os.path.splitext(os.path.basename(f))[0] not in used:
            os.remove(f)


def cmd_process(ctx, run, clean=False):
    plan = read_json(os.path.join(run, "plan.json"))
    renders = read_json(os.path.join(run, "renders.json"))
    log("SLYCE: processing %d elements" % len(plan["elements"]))
    res = slyce_process.process(plan, renders, ctx.out, ctx.rules, clean=clean,
                                log=lambda m: log(m, detail=m.startswith("  ") or "deciding..." in m))
    manifest = {
        "slyce": VERSION, "psd": ctx.psd, "run": os.path.basename(run), "root": plan["rootName"],
        "document": {"width": plan["document"]["width"], "height": plan["document"]["height"]},
        "rules": slyce_rules.rules_path(ctx.out),
    }
    manifest.update(res)
    manifest["summary"] = summarise(res)
    manifest["verify"] = cmd_verify(ctx, run, manifest)
    write_json(os.path.join(ctx.out, "manifest.json"), manifest)
    comp = os.path.relpath(os.path.join(run, "composite.png"), ctx.out).replace("\\", "/")
    review = slyce_review.write(ctx.out, manifest, comp if os.path.exists(os.path.join(run, "composite.png")) else None)
    # Review sheet for the reviewer agent: every exported sprite as written, numbered.
    items = []
    for sp in res["sprites"]:
        f = os.path.join(ctx.out, sp["file"])
        items.append((slyce_png.read_png(f) if os.path.exists(f) else None,
                      {"name": sp["name"], "file": sp["file"], "role": sp["role"], "kind": sp["kind"],
                       "texture": sp["texture"], "scale": sp.get("scale"), "placed": sp["placed"], "path": sp["path"]}))
    review_sheets = slyce_sheet.make_sheet(items, os.path.join(ctx.state, "review_sheet.png"))
    import slyce_review_brief
    comp_full = os.path.join(run, "composite.png")
    brief = slyce_review_brief.write(os.path.join(ctx.state, "review_brief.md"), manifest, [fwd(p) for p in review_sheets],
                                     fwd(comp_full) if os.path.exists(comp_full) else None)
    status = {}
    for s in res["sprites"]:
        status[s["status"]] = status.get(s["status"], 0) + 1
    out = {"output": ctx.out, "review": review, "manifest": os.path.join(ctx.out, "manifest.json"),
           "reviewBrief": brief, "sheetsIn": ctx.state, "reviewSheets": [os.path.basename(p) for p in review_sheets], "composite": os.path.join(run, "composite.png"), "files": status}
    out.update(manifest["summary"])
    v = manifest["verify"]
    out.update({"stale": res["stale"], "removed": res["removed"], "warnings": collapse(res["warnings"]),
                "verify": dict(v, issues=collapse(v.get("issues"))) if v.get("issues") else v})
    if len(out["warnings"]) < len(res["warnings"]):
        out["warningsTotal"] = len(res["warnings"])   # all of them: manifest.json "warnings"
    return out


def cmd_verify(ctx, run, manifest=None):
    """The mechanical checks (names, files, sizes, links, coverage): see slyce_verify. Stored in the manifest."""
    import slyce_verify
    manifest = manifest or read_json(os.path.join(ctx.out, "manifest.json"))
    plan_p, tree_p = os.path.join(run, "plan.json"), os.path.join(run, "tree.json")
    plan = read_json(plan_p) if os.path.exists(plan_p) else None
    tree = read_json(tree_p) if os.path.exists(tree_p) else None
    res = slyce_verify.verify(ctx.out, manifest, plan, tree, ctx.rules)
    log("SLYCE verify: %s" % ("pass" if res["pass"] else "%d issues" % len(res["issues"])))
    for i in res["issues"]:
        log("  " + i, detail=True)   # the issues reach the screen once, in the command's JSON
    return res


def summarise(res):
    """The manifest's summary block: counts, textures by size and their memory (RGBA, uncompressed)."""
    cats, sizes = {}, {}
    for s in res["skipped"]:
        cats[s["category"]] = cats.get(s["category"], 0) + 1
    px = 0
    for s in res["sprites"]:
        t = s.get("texture") or {}
        k = "%dx%d" % (t.get("width", 0), t.get("height", 0))
        sizes[k] = sizes.get(k, 0) + 1
        px += t.get("width", 0) * t.get("height", 0)
    return {"sprites": len([s for s in res["sprites"] if s["kind"] != "part"]),
            "parts": len([s for s in res["sprites"] if s["kind"] == "part"]),
            "duplicates": len(res["duplicates"]), "tintedFills": len(res["tintedFills"]), "gradients": len(res["gradients"]),
            "texts": len(res["texts"]), "skipped": cats, "warnings": len(res["warnings"]),
            "textures": dict(sorted(sizes.items(), key=lambda kv: -int(kv[0].split("x")[0]))),
            "textureMB": round(px * 4 / 1048576.0, 1)}


def cmd_check(timeout):
    import tempfile
    work = tempfile.mkdtemp(prefix="slyce_check_")
    try:
        done = run_jsx(work, "check", "slyce_check.jsx", {}, timeout)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    major = int(str(done.get("version", "0")).split(".")[0])
    return {"photoshop": done.get("version"), "ok": major >= MIN_PS_MAJOR, "openDocuments": done.get("documents"),
            "platform": platform.system(), "python": platform.python_version(), "slyce": VERSION,
            "numpy": _numpy_version(), "pillow": _pillow_version()}


def _numpy_version():
    try:
        import numpy
        return numpy.__version__
    except ImportError:
        return None   # SLYCE works without it, only slower: `python install_skill.py` installs it


def _pillow_version():
    try:
        import PIL
        return PIL.__version__
    except ImportError:
        return None   # SLYCE reads PNGs without it, only slower: `python install_skill.py` installs it


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # --timeout works before or after the command name (`slyce.py --timeout 60 run ...` or `slyce.py run ... --timeout 60`).
    # SUPPRESS keeps a command's own (absent) value from overwriting the one given before the command.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--timeout", type=int, default=argparse.SUPPRESS, help="seconds per Photoshop step (default 3600)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", parents=[common])
    t = sub.add_parser("test", parents=[common], help="re-process already exported PSDs without Photoshop and compare with a baseline")
    t.add_argument("--psd", action="append", help="PSD to test (repeatable; default: tests/cases.json)")
    t.add_argument("--save", action="store_true", help="accept this result as the new baseline")
    t.add_argument("--approve", action="store_true", help="Ali approved this export: keep rules + fingerprint in tests/golden/")
    r = sub.add_parser("rule", parents=[common], help="change slyce_rules.json one checked entry at a time",
                       description="rule add <key> <pattern> [value] | rule remove <key> <pattern> [value] | "
                                   "rule set <key> <value> | rule show [key] | rule help [key]; "
                                   "--json '{\"rename\": {...}, \"ignore\": [...]}' adds many at once")
    r.add_argument("action", choices=["add", "remove", "set", "show", "help"])
    r.add_argument("key", nargs="?")
    r.add_argument("pattern", nargs="?")
    r.add_argument("value", nargs="?")
    r.add_argument("--psd")
    r.add_argument("--out", help="output folder (default: a folder named after the PSD, next to it)")
    r.add_argument("--json", dest="batch", help="many changes at once, as one JSON object")
    for name in ("run", "redo", "analyse", "plan", "export", "process", "verify"):
        p = sub.add_parser(name, parents=[common])
        p.add_argument("--psd", required=True)
        p.add_argument("--out", help="output folder (default: a folder named after the PSD, next to it)")
        p.add_argument("--run", dest="run_id", help="run id (default: latest)")
        p.add_argument("--full", action="store_true", help="render everything again, ignoring the render cache")
        p.add_argument("--clean", action="store_true", help="delete sprites an earlier SLYCE run wrote that this run no longer makes")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds per Photoshop step")
    a = ap.parse_args()

    if a.cmd == "check":
        print(json.dumps(cmd_check(min(a.timeout, 120)), indent=2))
        return
    if a.cmd == "rule":
        if a.action == "help":
            print(json.dumps(slyce_rules.help_text(a.key), indent=2))
            return
        if not a.psd:
            raise SystemExit("rule %s needs --psd" % a.action)
        out = Ctx(a.psd, a.out).out
        if a.action == "show":
            print(json.dumps(slyce_rules.show(out, a.key), indent=1))
            return
        if a.key is None and a.batch is None:
            raise SystemExit("rule %s needs a key (or --json)" % a.action)
        print(json.dumps(slyce_rules.edit(out, a.action, a.key, a.pattern, a.value, a.batch), indent=1))
        return
    if a.cmd == "test":
        import slyce_test
        results = []
        for psd in slyce_test.cases(a.psd):
            t0 = time.time()
            r = slyce_test.run_case(psd, a.save, a.approve)
            r["minutes"] = round((time.time() - t0) / 60.0, 1)
            results.append(r)
        print(json.dumps({"pass": all(r["pass"] for r in results), "cases": results}, indent=2))
        sys.exit(0 if all(r["pass"] for r in results) else 1)
    ctx = Ctx(a.psd, a.out)
    ctx.prune_copies()
    open_log(os.path.join(ctx.state, "log.txt"))
    result = {}
    timings = {}
    started = time.time()

    def timed(stage, fn, *args):
        t0 = time.time()
        out = fn(*args)
        timings[stage] = round(time.time() - t0, 1)
        return out

    if a.cmd in ("run", "analyse"):
        result["analyse"] = timed("analyse", cmd_analyse, ctx, a.timeout)
    if a.cmd == "verify":
        run = ctx.run_dir(a.run_id)
        res = cmd_verify(ctx, run)
        m = read_json(os.path.join(ctx.out, "manifest.json"))
        m["verify"] = res
        write_json(os.path.join(ctx.out, "manifest.json"), m)
        print(json.dumps(res, indent=2))
        sys.exit(0 if res["pass"] else 1)
    if a.cmd != "analyse":
        run = ctx.run_dir(None if a.cmd == "run" else a.run_id)
        if a.cmd in ("run", "redo", "plan"):
            result["plan"] = timed("plan", cmd_plan, ctx, run)
        if a.cmd in ("run", "redo", "export"):
            result["export"] = timed("export", cmd_export, ctx, run, a.full, a.timeout)
        if a.cmd in ("run", "redo", "process"):
            result["process"] = timed("process", cmd_process, ctx, run, a.clean)
    timings["total"] = round(time.time() - started, 1)
    result["timings"] = timings
    result["log"] = _LOG[0].name if _LOG else None   # every progress line, per element
    _log_timings(ctx, a.cmd, result)
    print(json.dumps(result, indent=2))


def _log_timings(ctx, cmd, result):
    """Appends one line per command to <out>/.slyce/timings.jsonl (seconds per stage, sprite counts), so the
    time a PSD takes can be measured across runs; also stored in manifest.json after a process step."""
    p = result.get("process") or {}
    e = result.get("export") or {}
    line = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "command": cmd, "psd": ctx.psd, "seconds": result["timings"],
            "layers": (result.get("analyse") or {}).get("layers"), "renders": e.get("renders"), "rendered": e.get("rendered"),
            "sprites": p.get("sprites"), "parts": p.get("parts"), "duplicates": p.get("duplicates")}
    try:
        os.makedirs(ctx.state, exist_ok=True)
        with open(os.path.join(ctx.state, "timings.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        mpath = os.path.join(ctx.out, "manifest.json")
        if p and os.path.exists(mpath):
            m = read_json(mpath)
            m["timings"] = line
            write_json(mpath, m)
    except OSError:
        pass


def _crash_site(e):
    """file:line of the innermost SLYCE frame of an exception, for a one-line error."""
    tb, site = e.__traceback__, None
    while tb is not None:
        f = tb.tb_frame.f_code.co_filename
        if os.path.dirname(os.path.abspath(f)) == HERE:
            site = "%s:%d" % (os.path.basename(f), tb.tb_lineno)
        tb = tb.tb_next
    return site


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0) and not isinstance(e.code, int):
            print(json.dumps({"error": str(e.code)}, indent=2))
            log("SLYCE error: %s" % e.code, detail=True)   # on screen once: the JSON below
            sys.exit(1)
        raise
    except KeyboardInterrupt:
        raise
    except Exception as e:
        # Any other failure still answers in JSON; the Python details go to the log, not the agent's context.
        import tempfile
        import traceback
        crash = os.path.join(tempfile.gettempdir(), "slyce_crash.txt")
        try:
            with open(crash, "w", encoding="utf-8") as f:
                f.write(" ".join(sys.argv) + "\n\n" + traceback.format_exc())
        except OSError:
            crash = None
        print(json.dumps({"error": "%s: %s" % (type(e).__name__, e), "where": _crash_site(e), "details": crash}, indent=2))
        sys.exit(1)
