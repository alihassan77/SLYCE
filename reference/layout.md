# SLYCE layout

## The skill folder

```
<skill>/
  SKILL.md                the workflow
  README.md               team guide
  reference/rules.md      slyce_rules.json reference and every detection rule with its thresholds
  reference/decisions.md  what SLYCE decides (skips, roles, slicing order, duplicates, sizing, names)
  reference/layout.md     this file
  reference/house_rules.md  Ali's export rules (the planner plans by them, the reviewer checks them); add new feedback here
  reference/slyce_glossary.example.md  template for a game's naming words (slyce_glossary.md near the PSDs; Ali fills it)
  agents/                 slyce-planner.md, slyce-reviewer.md (the two agents)
  scripts/slyce.py        CLI: check, run, redo, analyse, plan, export, process, verify, rule, test
  scripts/slyce_plan.py   tree.json + rules -> plan.json (what to render, what to skip)
  scripts/slyce_process.py renders -> sprites: skips, then slyce_decide.py (fills, slices, gradient boxes),
                          slyce_dupes.py (duplicates), slyce_write.py (sizing, states, parts); helpers in slyce_shapes.py
  scripts/slyce_test.py   regression test: re-process exported PSDs without Photoshop, compare with a baseline
  scripts/slyce_brief.py  plan_brief.md: a short digest of tree.json + plan.json for the planner
  scripts/slyce_review_brief.py  review_brief.md: a short digest of manifest.json for the reviewer
  scripts/slyce_verify.py the mechanical checks after every export (names, files, sizes, links, coverage)
  scripts/slyce_imaging.py, slyce_png.py, slyce_sheet.py, slyce_review.py, slyce_rules.py
  scripts/install_skill.py installs the skill into ~/.claude/skills/slyce and the agents into ~/.claude/agents
  photoshop/              slyce_read.jsx, slyce_export.jsx, slyce_common.jsx, slyce_check.jsx, json2.jsx, slyce_com.js
```

## A PSD's output folder

```
<PSD folder>/<PSD name>/
  Sprites/<Name>.png, Sprites/<Art>/<Art>-<Part>.png
  manifest.json      elements (role, treatment, decisions, rules: the slyce_rules.json entries that matched), sprites (texture size, content rect, scale, borders,
                     placed bounds in PSD px, status), duplicates, tintedFills, gradients (gradient boxes
                     with Gradient2 keys), texts, skipped (category + reason), artboards, stale/owned files,
                     summary (counts, textures by size, textureMB), timings
  review.html        the review sheet
  slyce_rules.json   per-PSD rules (created on the first run)
  .slyce/runs/       last 3 runs: psd_copy, tree.json, thumbs/, composite.png, plan.json, renders.json
  .slyce/cache/      rendered elements by content signature; _results.json keeps slicing and duplicate results for re-runs
  .slyce/log.txt     every progress line of the last command (per element)
  .slyce/names.json  each layer's sprite name in the last plan (numbered names stay put)
  .slyce/plan_brief.md, plan_sheet-<n>.png + plan_sheet.json      for the planner (6 x 6 per page)
  .slyce/review_brief.md, review_sheet-<n>.png + review_sheet.json, review_round<N>.md   for the reviewer
  .slyce/timings.jsonl  seconds per stage, one line per command
```
