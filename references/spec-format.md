# Flow spec format

The spec is a JSON file (`<name>.flow.json`) that says **what** is in the diagram.
`scripts/build_flow.py` decides **where** everything goes and writes the `.excalidraw`.

## Top level

Use either `sections` (one or more big titled frames side by side) or plain `nodes`.

```json
{
  "sections": [ { "id": "sr", "title": "Speech Recognition", "nodes": [ ... ] } ],
  "edges": [ ... ],
  "notes": [ ... ]
}
```

```json
{
  "title": "Optional big title above the flow",
  "nodes": [ ... ],
  "edges": [ ... ]
}
```

Use one section per major subsystem. A small flow doesn't need sections.

| top-level field | meaning |
|------------------|---------|
| `aspect` | override the width:height `build_flow.py` wraps long chains toward (default 2.4, or `--target-aspect` on the command line). Lower = taller/narrower, higher = wider/flatter. |
| `storyName` | name used to prefix every box's `story` strip (default `"Tejas:"`). Set once per spec if "the story" (SKILL.md) uses a different person/example name. |

## Box (node)

| field      | meaning |
|------------|---------|
| `id`       | unique, short, code-like (`vad`, `isSpeech`) — edges refer to it |
| `title`    | the heading. Decisions end with ` ?` ("Hangover ?") |
| `desc`     | short description: one or two lines on what it is. `\n` for line breaks; code-like lines (with `=`, `{`, `;`, `->`, or indented) are kept unwrapped. Plain words first — `build_flow.py` warns if it wraps past ~7 lines (split it; the warning also names a wider `"wrap"` to try if one would fit it without cutting content) or opens with a bare call/identifier like `doThing():` (say what it does first, name it after) |
| `children` | nested sub-parts drawn **inside** this box |
| `dashed`   | `true` for a dashed outline (used for nested sub-parts and groups of counters/state) |
| `layout`   | for a box with children: `"row"` (side by side, default when there are no arrows between them — 3+ children auto-wrap into a centred multi-row grid instead of one wide band, the same way a section's own top-level rows wrap), `"column"` (stacked, never wraps), `"flow"` (arrange by arrows, wraps too if it gets wide) |
| `rank`     | force the column (0 = leftmost) within its container. Every downstream successor is then re-pushed forward if needed, so overriding one node's rank can never leave it sharing a column with its own child (`build_flow.py` reruns its forward pass once after overrides are applied) — but it can still shift later nodes rightward and widen the canvas; try reordering nodes first, and revert an override that doesn't strictly help. Also: an edge *into* a node from an earlier, unrelated root (two independent starting points, one with an edge that happens to point at the other) still counts as a forward constraint and pushes that node's rank later even though the two aren't really "step before/after" each other — if a node's rank looks pushed further right than its own edges explain, look for an edge landing on it from a different root, not just `rank`/`via` |
| `row`      | force the order within its column (0 = top) |
| `wrap`     | description wrap width in px (default 300) |
| `width` / `height` | minimum size, rarely needed |
| `side`     | `"above"` / `"below"` / `"auto"` (default). `above`/`below` makes this box a **satellite**: a producer traced backwards, stacked directly over (or under) the box it feeds instead of taking a column on the main spine — a whole reverse tree becomes a neat tower with short vertical arrows. Used by the tree workflow (`tree.py`). |
| `anchor`   | for a satellite: the box it hangs off. Defaults to its only outgoing edge's target. |
| `leaf`     | `true` for a deliberate full stop outside the code (hardware, a user action, a remote server, a config value, "continue here"): a small, quiet, one-line box — no children, no story. Never leave an arrow dangling where the code stops. |
| `openIn` / `openOut` | a note (or list) for an unresolved input/output end, drawn as red `from ? (not traced yet)` / `to ? (not traced yet)` text with a short red arrow into/out of the box. This is how a run that is still being traced stays honest: the hole is visible, never silent. `tree.py open-end` sets it and `close-end` clears it. |
| `story`   | **the story** (SKILL.md): a string, or a list of lines for multiple values, showing what one worked example (a real name, a real utterance, real numbers derived from the code's own constants) looks like at this box's stage. Renders as plain text pinned to the bottom of the box, same left margin and wrap as the description — no border — prefixed with the spec's `storyName` (default `"Tejas:"`) unless the first line already opens with that name. Only put it on boxes on the example's own main path, and never repeat the previous box's strip verbatim — each one has to change. `build_flow.py` reports coverage as `boxes with story: N of M` and treats story text as shown for nothing-hidden purposes, same as `desc`. |

If children have no arrows between them but each has its own arrow out to a *different* external
box, set `"layout": "column"` explicitly — the `"row"` default packs them into one band, so a
middle child's exit arrow has to clip past its siblings to leave.

## Arrow (edge)

```json
{ "from": "vad", "to": "isSpeech", "label": "Output (0,1)", "style": "dotted" }
```

- `from` / `to`: any box id at any depth. A nested child can point to a box outside its parent.
  Never connect a box to its own parent. Being inside already shows that it belongs there.
- `label`: what flows along the arrow, or the condition (`True`, `No`, `Audio chunks`,
  `Only valid after isInSpeech = True`). `\n` splits a long label onto two lines.
- `style`:
  - `solid`: the main path (default)
  - `dotted`: the output goes to **only one** of the boxes it fans out to, and `condition` says what
    picks it (`"condition": "t < 30 s"` → 1.1, `"t > 30 s"` → 1.2). Required, not optional: an
    unlabelled dotted arrow makes the reader guess. When alternatives rejoin, their arrows into the
    merge box stay dotted; if both really feed the next box the arrows are solid instead
  - `dashed`: conditional, optional, feedback or retry path ("only valid after…", "if it fails, retry")
- `via`: `"above"` or `"below"` — force which side of the straight line between the two boxes the
  elbow detour passes on. Use it when the automatic choice crosses another arrow or a box and
  reordering nodes doesn't fix it (`build_flow.py`'s layout warnings will name the arrow to fix).
  On an edge whose boxes are stacked vertically (e.g. one crossing a wrapped row), there's no
  "side" in the same sense — `via` instead biases the crossing point toward the `from` box's end
  (`"above"`, the default) or the `to` box's end (`"below"`).

All arrows come out as elbow arrows with one arrowhead at the end, attached to boxes at both ends.
Arrows that point backwards (to the left) are routed underneath as a loop.

`build_flow.py` also geometrically checks every build for an arrow drawn through a box/note it
isn't attached to — including a parent container's own title/description text when the arrow is
only bound to a nested child, not the container itself (a nested child's box is exempt from being
an obstacle to its own container, but the container's visible header text still is) — for two
arrows that actually cross, and for two arrow labels that overlap each
other or that an unrelated arrow's line is drawn across — printing each offender by name, with its
wrapped-row container (e.g. which section) and an approximate `~(x,y)px` on the canvas, under
`layout warnings: N`. This is a real check, not just a style lint — fix a geometry warning by
reordering nodes, setting `rank`/`row`, or adding `via`, and fix a label problem by spacing the
edges apart or merging two edges with the same real-world outcome into one. If `via` on the two
arrows a crossing warning names doesn't help, try it on a third edge sharing the same corridor
instead. It also flags a loop-back edge whose routed path spans more than half the canvas width
("loops back across N% of the canvas") — the fix is to move the looping box nearer the edge's
other end (or split it per-writer), never to delete the edge. It also flags a **wrapped row far
narrower than its own widest sibling row** (`<row> is only N% as wide as its widest row
sibling`) — a short row can be densely packed inside its own bounding box and still leave the
canvas with a blank corner, since the canvas width is set by the widest row; fix it by moving a
box across the cut or giving the narrow row's content a second internal row. It flags a
**converged-on hub** the
same way: a box written to by 3+ other boxes whose x-positions span over half the canvas (a
shared status/state box like `listeningState` touched early, mid and late) prints `<id> is
written to by N boxes (...) spanning M% of the canvas` — the fix is a per-writer near-copy of the
box with a short tying note, not rank/`via` nudging on the long arrows reaching it (see
SKILL.md's Target shape). It also flags a box nested more than two levels inside its top-level
or section ancestor (parent > child > grandchild is the most a reader should have to peel back) —
flatten a deeper layer into its own sibling child box instead. It also flags an arrow segment
that runs alongside a box's own border for a long stretch without touching it (reads as a second,
fainter outline on the box) and two different arrows' segments that run parallel to each other
closer than one label's own height apart (close enough to read as one thick line, or to stack
their labels once drawn) — fix either by rerouting further out (`via`) or merging the two edges if
they share the same real-world outcome. A chain that wraps into multiple rows no longer connects
across an empty row-gutter with one long trunk line once that line would span more than ~1,500px
of empty canvas — `build_flow.py` replaces it automatically with a short connector-stub pair (one
arrow leaving the source naming where it continues, one arriving at the target naming where it
came from), reported as `wrapped-row connectors replaced with stub pairs instead of a long trunk
line: N`.

## Note (red)

```json
{ "for": "isAssertive", "text": "Why do we need 2 separate thresholds?" }
```

A note is drawn in red right under the box's own title, before its description — a fixed spot,
never floating loose above the canvas. Red is only for review notes, open questions and TODOs,
never for the flow itself. Keep each note to one short clause — two notes, not one run-on note.
Prefer a short Q&A framing for a non-obvious decision over a bullet list of bare parameters.

A question you'd ask the owner but can't (a scope call, something unverifiable from source) is
also a note, phrased as the question, e.g. `"ASSUMPTION: is the hand-off point requestTurn(), or
should the pre-checks inside submitPatientUtterance count too?"`.

## Full example

```json
{
  "storyName": "Priya:",
  "sections": [{
    "id": "sr", "title": "Speech Recognition",
    "nodes": [
      {"id": "audio", "title": "Audio", "desc": "Raw mic input, 48kHz stereo",
       "story": "\"Hi, how are you\" spoken aloud, 1.1s, 48kHz stereo = 105,600 samples"},
      {"id": "pre", "title": "Pre Processing", "desc": "Turns raw audio into what the VAD expects.",
       "story": "105,600 samples -> mono, 16kHz -> 17,600 samples -> 31 chunks of 576", "children": [
        {"id": "fmt", "title": "Format Conversion", "desc": "Stereo → mono, 48kHz → 16kHz", "dashed": true},
        {"id": "chunk", "title": "Chunking", "desc": "576-sample chunks = 32ms each", "dashed": true}
      ]},
      {"id": "vad", "title": "Voice detector (Silero VAD)", "desc": "LSTM model. Outputs a speech probability 0 → 1",
       "story": "chunk 1 of 31 -> probability 0.86"},
      {"id": "isSpeech", "title": "Is it speech? (isSpeech ?)", "desc": "isSpeech = probability >= 0.50.\nExample: 0.72 >= 0.50 -> True",
       "story": "0.86 >= 0.50 -> True"},
      {"id": "isAssertive", "title": "Loud enough to interrupt? (isAssertive ?)", "desc": "Louder speech used for barge-in."},
      {"id": "watch", "title": "Stop Watches", "desc": "Counts voiced and silent time."}
    ]
  }],
  "edges": [
    {"from": "audio", "to": "pre", "label": "Audio"},
    {"from": "fmt", "to": "chunk"},
    {"from": "pre", "to": "vad", "label": "Input (576 samples)"},
    {"from": "vad", "to": "isSpeech", "label": "Output (0,1)", "style": "dotted"},
    {"from": "vad", "to": "isAssertive", "label": "Output (0,1)", "style": "dotted"},
    {"from": "isSpeech", "to": "watch", "label": "True"},
    {"from": "isAssertive", "to": "watch", "label": "Only valid after\nisInSpeech = True", "style": "dashed"}
  ],
  "notes": [{"for": "isAssertive", "text": "Why do we need 2 separate thresholds?"}]
}
```
