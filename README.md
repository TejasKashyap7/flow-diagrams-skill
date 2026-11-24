# flow-diagrams skill

A Claude Code skill that draws flow diagrams as Excalidraw files in my hand-drawn house style:
a neat professional look (no sloppiness, Nunito font, single ink colour), elbow arrows with labels,
boxes with a heading plus a short description, nested sub-parts, dotted lines for parallel
alternatives, and red only for review notes.

## Install on a machine

```bash
git clone https://github.com/TejasKashyap7/flow-diagrams-skill.git ~/Documents/skills/flow-diagrams-skill
mkdir -p ~/.claude/skills
ln -s ~/Documents/skills/flow-diagrams-skill ~/.claude/skills/flow-diagrams
```

To update later, run `git -C ~/Documents/skills/flow-diagrams-skill pull`.

Requirements: Python 3. The PNG preview also needs Playwright:
`pip install playwright && playwright install chromium`
(if that pip install is blocked by the system, add `--break-system-packages`).
`render_flow.py` prints this same hint itself if Playwright is missing.

## Layout

- `SKILL.md`: the style rules and the workflow Claude follows
- `references/spec-format.md`: the JSON spec Claude writes for each diagram
- `scripts/build_flow.py`: spec → `.excalidraw`. Lays out columns, **wraps a long chain into rows
  toward a target aspect ratio** (default 2.4:1 — override with a spec's own `"aspect"` field or
  `--target-aspect`) by a one-pass dynamic program that also avoids cutting a row in the middle of
  a hub's edges, routes elbow arrows (`"via": "above"/"below"` on an edge to force a lane, crossing
  a wrapped row through its gutter instead of through whatever box a plain column restart lands
  on — and replacing a trunk wire that would otherwise cross an empty row-gutter for more than
  ~1,500px with a short connector-stub pair instead), runs the style check, and prints a layout
  report: final size/aspect/box/arrow counts, story coverage (`boxes with story: N of M`), then
  `layout warnings: N` for anything it found wrong — an arrow drawn through a box, through another
  arrow, or through a parent container's own title/description text (a nested child's edge isn't
  exempt from its own container's visible header just because it's exempt from the container's
  full rectangle), an arrow running alongside a box's own border for a long stretch, two arrows'
  segments running parallel closer than one label's own height apart, two arrow labels overlapping
  (or a label crossed by an unrelated arrow), a box converged on from 3+ far-apart writers, a
  mostly-empty row/strip, a wrapped row far narrower than its own widest sibling row (densely
  packed but still leaving a blank canvas corner, since the canvas width is set by the widest
  row), a loop-back arrow spanning most of the canvas width, a title/description that opens with
  a bare function call, one that's run past ~6 lines (with a wider `"wrap"` to try, if one would
  fit it), or a box nested more than two levels deep — each named, with its own wrapped-row
  container and an approximate `~(x,y)px` on the canvas so it's easy to find in a render.
  A nested box (depth > 0) defaults to a thinner, dashed outline so nesting reads as a deliberate
  step-in rather than a frame drawn around a frame; only a depth-0 or section box stays a heavy
  solid line. A box on an example's main path can carry a `"story"` field (see
  `references/spec-format.md` and SKILL.md's "The story") rendered as plain text pinned to its
  bottom, same margin as the description, showing one real worked example's numbers at that stage.
  `--copy` puts it on the clipboard; `--check file.excalidraw` checks an existing file's style
  only (not geometry).
- `scripts/render_flow.py`: `.excalidraw` → PNG preview (dark mode). Warns loudly and
  auto-switches to `--tiles` (1500x1100 crops, 10% overlap, plus a downscaled overview) if the
  diagram is too big to screenshot safely in one piece — Chromium's own screenshot ceiling is
  ~16,384px, past which a single capture used to come out silently blank with no error.
