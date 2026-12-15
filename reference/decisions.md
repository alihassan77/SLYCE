# What SLYCE decides

FUZIO's slicing rules as SLYCE applies them; every threshold is in `rules.md`. Read this for a specific question ("why was this 3-sliced?"), not in full.

SLYCE follows the FUZIO spec (sections 8, 9, 10.3, 12.3, 14.3) for every slicing decision, plus SLYCE's own skips for what an engine rebuilds. Each artboard is its own canvas.

## Skipped and listed (manifest `skipped`, with a category)

| Found | Category |
|---|---|
| Hidden layer / group, opacity 0, empty or stray pixels | `hidden`, `empty` |
| Text layer: string, font, size, colour, effects in `texts` for TextMeshPro (12.3). Text inside a styled group is baked into that image | `text` |
| Name word glow/shine/light/ray/sparkle/particle/flare/bloom/fx/..., blend mode Screen/Add/Lighten/Color Dodge, or soft translucent pixels (glows, bokeh, feathered shadows) | `fx` |
| Layer under opaque layers above, or off its artboard (8.2) | `covered` |
| Full-screen image under a translucent full-screen dim box | `mockup` |
| One raster layer (or a smart object holding one) that is a whole UI section flattened: a box/bar/panel holding 3+ objects side by side, or objects plus baked text, or 3+ similar solid objects apart. Decided from its thumbnail, never size or name; one object of any size, lettering, a painting, soft dots and anything unclear are exported (`slyce_snapshot.py`; `keep` overrides) | `snapshot` |
| Large image (half the artboard or more) below the artboard's background: references and alternative backgrounds | `behind` |
| Inside the background group: overlays added on the painting (shine, sparkles, twinkle, particles, flares, light blend modes, rule `animate`) are pulled out of the baked background and handled on their own; rule `bake` keeps one in | pulled out |
| Clipped, adjustment and non-Normal blend layers | rendered merged with the layer below (8.1) |

## Roles

`title`: the largest text with a style TMP cannot draw (bevel, inner shadow, glow, satin, pattern, warp), or the styled group holding it, or (with no such text) art at the top named like the PSD or with title/logo in its name; an image of at most 512 px. `composed`: a group with a layer style, a group of 6+ pieces without text (vector titles, icons), or overlapping art (chest, gift); one image, or its **parts** instead when drawn together they redraw it (SSIM >= 0.70, 14.3): an object exported in parts ships only as its parts. `background`: the background **as a whole**: a group named bg/background/backdrop covering half its artboard (or rule `background` on a group) is rendered as ONE image with everything static in it (room, floor, glows, shadows, props), large images below its base layer left out; otherwise art filling 90 % of its artboard. Backgrounds are fitted (aspect kept) and padded into one 2048 x 2048 texture (`backgroundSize`): a 1870 x 2436 tablet background becomes 1572 x 2048 inside 2048 x 2048. `box`: shape and fill layers, UI names (btn, bar, frame, panel, ...), and art whose silhouette is a box or rounded box or that slices losslessly to 60 % or less (buttons, bars). `art`: everything else. Rules `box`, `art`, `title`, `background` override.

## Decision order (9.1)

| Role | Result |
|---|---|
| art, composed, title | whole sprite |
| background | the background group: one image fitted and padded into 2048 x 2048; a single layer: tinted fill if flat, 9-slice if it slices, else the same 2048 square |
| box | 1. **tinted fill**: one flat colour in a box, rounded box (equal radii) or ellipse, checked by redrawing it (SSIM >= 0.98, MAE <= 3): no sprite, use the white box / circle tinted (9.10)  2. **9-slice** of the whole element (9.2)  3. **gradient box**: linear gradient at 0/90/180/270 deg running over 256 px or more (shorter: baked into the sprite), frame 9-sliced: frame sprite + Gradient2 keys, checked by rebuilding it (9.4)  4. **3-slice** along the flat axis (9.3), its centre kept wide enough that the content is about square, and a fill bar cut straight by a mask made round at both ends  5. **header split**: header band whole, body sliced (9.7)  6. whole |

Radial and angle gradients are exported (FUZIO rebuilds radial looks from soft circles, 9.5, which needs the kit's soft circle; listed in warnings).

## Duplicates (10.3)

, largest first: copies of one smart object; identical pixels in any of 8 rotations/mirrors; resized, freely rotated or mirrored copies (scale from alpha mass, angle from principal axes, SSIM >= 0.985 reused, 0.96–0.985 reused and flagged); a tinted copy of a grey sprite. Identical sliced sprites also merge, and a whole box that a sliced sprite draws at its size. Two drawings of the same object that are not pixel copies stay separate; rule `reuse` (`{"<layer pattern>": "<sprite name>"}`) makes one reuse the other when the user says they look the same.

## Planning for future use

 (the planner decides, the reviewer checks): `headroom` renders animating art (active collectibles, rewards) from its smart object at up to 2x its placed size; `states` exports states hidden inside smart objects (a light's lit glow); `parts` splits pieces the artist grouped for animation (tree tiers); coloured drop shadows on art become separate white `-Shadow` sprites that Unity tints (black ones stay baked; `bakeShadow`); `unpack` converts a smart object that holds a whole section (list rows, a tab bar) into ordinary layers in SLYCE's copy, so its pieces are planned one by one. `tree.json` lists every layer inside each smart object, hidden ones too (`smartObject.contents`).

## Sizing (9.8)

: `size = 2^ceil(log2(longest side))`, 32–1024 px (`minSize`, `maxSize`): art is never shrunk, it is padded up to the next size (Ali; rule `maxShrink` allows a set percentage of shrinking); headroom renders take the nearest size but never below their size in the PSD; sliced sprites are never resampled; the title is at most 512 px; parts keep their whole's scale; soft sprites (shadows, glows) round down; stroked UI shapes are never shrunk below 0.8 (they go up a size); backgrounds are fitted and padded into 2048 x 2048, a gradient-only background is not exported.

## Names

Names are semantic, FUZIO 10.2 `Role-Variant` (`Btn-Play`, `Title-CharmQuest`, `Charm-Bell`, `Bg-Room`): the planner sets them with `rename` rules; without one a name comes from the PSD layer name (`Btn close copy 2` -> `Btn-Close`), unique with `-2`, `-3`, and the plan warns about names that break the rule. Numbered names stay with their layers between runs (`.slyce/names.json`): adding or removing a same-named layer does not rename the others.
