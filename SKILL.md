---
name: slyce
description: "Slyce: PSD exporting assets and UI skill by Ali. Plans (planner agent), exports (the main agent runs one command) and reviews (reviewer agent) a Photoshop PSD/PSB, turning all its UI and 2D art into optimized sprites with FUZIO's slicing rules and semantic names, the background baked as one 2048 x 2048 image (square power-of-two PNGs, 9-slice/3-slice boxes, deduplicated copies, composed art split into parts for animation) plus a manifest and an HTML review sheet. Skips what an engine should rebuild itself (text, glows, particles, plain gradients, flat colour boxes and circles, mockup screens, hidden and covered layers) and lists it with colours, radii, gradient stops and font info. Use whenever someone wants to export, slice, cut or extract the assets/sprites/UI/art from a PSD, prepare a Photoshop UI mockup for Unity or another engine, re-export a PSD after changes, or tune what a PSD export keeps or skips."
---

# Slyce: PSD exporting assets and UI skill by Ali

SLYCE copies a PSD, reads every layer in **the open Photoshop** (COM on Windows, AppleScript on macOS), decides what is an asset and writes optimized sprites, a `manifest.json` and `review.html`. Everything goes through `scripts/slyce.py`; below, `$SLYCE` = `python <skill>/scripts/slyce.py`.

Look things up only when needed: `reference/decisions.md` (what SLYCE skips, slices, merges and sizes, and why), `reference/rules.md` (every rule and threshold), `reference/layout.md` (skill and output folders), `reference/house_rules.md` (Ali's rules; the agents read it).

## Safety (never break these)

- The original PSD is only **copied**, never opened, changed or saved. Photoshop opens the copy in `.slyce/runs/<run>/psd_copy.psd` and closes it unsaved.
- SLYCE writes only inside the output folder: a folder **named after the PSD, next to it** (`--out` to put it elsewhere). It keeps the data of the last 3 runs but only the latest run's PSD copy, and deletes older runs and copies in `.slyce/runs/` only.
- `--clean` deletes only sprites that SLYCE itself wrote in an earlier run (tracked in `manifest.json` `owned`).
- Photoshop may have the user's own documents open; SLYCE touches only its own copy and temporary documents. Ask the user to finish any text edit or close open dialogs if Photoshop is busy (exit code 3).

## Workflow: planner -> export -> reviewer

Run each export in a **fresh session**: every step re-sends the whole conversation. Read only the commands' JSON and the agents' reports; never open tree.json, plan.json or manifest.json in full.

Two agents help: start them with the Agent tool as `slyce-planner` and `slyce-reviewer` (installed by `install_skill.py`; otherwise a `general-purpose` agent told to "follow <skill>/agents/slyce-<role>.md"; give the reviewer `model: "sonnet"` either way). Give each the skill folder, the PSD path and the output folder. You run every command, relay questions to the user, apply rule fixes and count rounds.

1. **Check:** `$SLYCE check` -> `ok: true` (Photoshop 2022 / v23+). If Photoshop is not running, ask the user to open it.
2. **Analyse + draft plan:** `$SLYCE analyse --psd "<file.psd>"`, then `$SLYCE plan --psd "<file.psd>"`. A 280 MB, 660-layer PSD takes ~2.5 min to analyse: run it in the background if your tool times out. This writes the planner's inputs: `.slyce/plan_brief.md` and the numbered `.slyce/plan_sheet-<n>.png` pages.
3. **Planner:** writes `slyce_rules.json` (names, background, ignores, title, roles, reuse) and `.slyce/plan_notes.md`, and returns open questions. **Ask the user only those questions**, apply the answers as rules, and show them the plan in a few lines.
4. **Export (you):** `$SLYCE redo --clean --psd ...` (minutes on a big PSD: run it in the background). Read its JSON: `export.errors`, `process.warnings` (each kind once; all in the manifest), `process.verify` (names, files, sizes, links, coverage) and the counts. Fix what `verify` lists with rules and run again before calling the reviewer. If Photoshop is busy or not running, ask the user; retry at most once.
5. **Reviewer:** reads `.slyce/review_brief.md` (written by every export), checks the export against the PSD and the rules and returns `PASS` or `FAIL` with concrete rule fixes as its final message (it writes no files). Save that report as `<out>/.slyce/review_round<N>.md` (N = this round), word for word.
6. **Loop:** the goal is **one cycle**. Stop at the first `PASS`; never add rounds to double-check. On `FAIL`, apply all fixes at once with `$SLYCE rule add --psd ... --json '{...}'` (`rule remove`, `rule set`, `rule help`; rules only, never SLYCE's scripts or the PSD; a fix that contradicts another rule goes to the user as a question), then repeat steps 4-5. **3 rounds is a safety cap, not a target.** If round 3 fails, or a fix "needs a person", stop and ask the user, listing the open issues with the reviewer's evidence.
7. **Report:** what was exported (count, names), the background (one 2048 x 2048 image), tinted fills, gradient boxes, duplicates, texts for TMP, skips by category, the review verdict and rounds, and `<output>/review.html` (open it with the browser tool if available).
8. **The PSD changed:** start again at step 2; the planner keeps the existing rules and plans only what is new. Unchanged layers come from the render cache; the manifest marks each sprite `new`, `changed` or `same`.

Small follow-ups ("rename this", "ignore that") need no agents: `$SLYCE rule add ...`, then `$SLYCE redo --clean --psd ...`, then look at the result.

Never report success while `process` lists render `errors` or `warnings` you have not looked at.

## Troubleshooting

- Every command prints one JSON result; on failure `{"error": "..."}` and exit 1. Per-element progress is in `<output>/.slyce/log.txt`, timings in `.slyce/timings.jsonl`.
- `Cannot reach Photoshop over COM` (Windows): open Photoshop once. For a specific version set `SLYCE_PS_PROGID=Photoshop.Application.180`.
- Exit code 3 / "stayed busy": a dialog is open or text is being edited in Photoshop.
- macOS: allow the terminal to control Photoshop (System Settings > Privacy & Security > Automation).
- A render error for one element is reported and the rest continues: see `.slyce/runs/<run>/render_error_*.json`.
- Something looks stale: `redo --full` renders everything again.
