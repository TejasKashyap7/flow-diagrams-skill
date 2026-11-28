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

Section layout (top level keys, all optional):

| key | meaning |
|-----|---------|
| `sectionsLayout` | `"auto"` (default): sections go left to right and wrap into a new row when the row would exceed `maxWidth`. `"row"`: one strip, never wraps. `"column"`: stacked vertically. |
| `maxWidth` | row width limit for `auto`. Default: chosen automatically so the wrapped page is about `aspect` : 1 |
| `aspect` | target page width : height, default 1.5 |
| `sectionMaxWidth` | width limit of one section: above it the `flow` layout folds its columns into bands (default 3400 px); a `rows` section wraps its rows at it (default 7500 px) |
| `sectionAspect` | target width : height of one section (default 1.5) |
| `sectionLayout` | default `layout` of every section: `"flow"` (default) or `"rows"` |
| `boxAspect` | target width : height of a leaf box; the build picks 1 to `maxColumns` text columns to approach it (default 1.3) |
| `maxColumns` | most text columns in one box body (default 3) |
| `sectionTitleAlign` | `auto` (default: left when the frame is much wider than the title, else centred), `left`, `center` |
| `sectionGap` | gap between sections (default 260 px) |
| `labelWidth` | label wrap width in px (default 230) |
| `orderSections` | default `true`: sections are ordered by their cross-section arrows (producer before consumer); `false` keeps spec order |

Budgets (printed as `budget` by the build): about 36 boxes, 14 per section, 1.3 arrows per box, few arrows over
1500 px; section and box ids share one namespace (prefix sections with `sec_`). Prefer one big `rows` section (the hand-made reference is one); use more sections only for independent subsystems, since every section boundary lengthens arrows (the per-section budget does not apply to a `rows` section). A small flow doesn't need sections. Cross-section arrows are routed
by the same obstacle-aware router as all others, around boxes and through the gaps between sections,
and they avoid crossing the borders of unrelated sections. Keep the section order logical in the spec and
let the tool order them; if the picture is too wide, lower `maxWidth` before anything else.

## Box (node)

| field      | meaning |
|------------|---------|
| `id`       | unique, short, code-like (`vad`, `isSpeech`) — edges refer to it |
| `title`    | the heading. Decisions end with ` ?` ("Hangover ?") |
| `desc`     | plain-words meaning (define jargon). `\n` for line breaks; code-like lines (with `=`, `{`, `;`, `->`, or indented) are kept unwrapped |
| `state`    | string or list: flags, counters, stopwatches this box owns, who sets, reads and resets them. Printed with a `State: ` prefix (not doubled if you write it) |
| `code`     | list of lines of real code or pseudocode, `//` comments allowed; never wrapped. Code only: prose goes in `desc` (the build warns about prose in `code`) |
| `example`  | worked numeric example(s), e.g. `0.83 >= 0.50 → true`. Give the case that fires and the case that does not |
| `why`      | the real reason a step or value exists (question and answer: what it prevents, where the value comes from, measured or guessed). If no reason is recorded anywhere, say so ("No reason recorded; looks like a guess") and add a red note. Never invent one; omit it on plumbing boxes. `"n/a"` (optionally with a few words, `"n/a: plumbing"`) means "looked, nothing to say": nothing is printed and the depth hint is satisfied; the same works for `example`, `code`, `state` and `exits`. The box prints `Why: ` in front; if your text already starts with "Why" no prefix is added, so write either `"keep a look-behind? Because ..."` or `"Why keep a look-behind? Because ..."` |
| `exits`    | list: outcomes that just end (dropped, error, state set), shown as `Exits:` lines in the box instead of extra boxes/arrows. Items are strings or `{"when": "False", "then": "dropped silently, no log"}`. They count as the decision's outcomes for the lint |
| `ledger`   | list of rows `{"flag", "meaning", "init", "sets": [...], "resets": [...], "reads": [...]}`; each list item is a box id or `{"by": id, "when": "after 0.16 s voiced"}`. The box prints the lifecycle of every flag in one place, and no flag arrows are needed. With top-level `flagNotes: true` each named box also gets a `Flags: sets X (when)` line (off by default: it repeats the ledger). Unknown ids are an error |
| `children` | nested sub-parts drawn **inside** this box |
| `dashed`   | `true` for a dashed outline (used for nested sub-parts and groups of counters/state) |
| `columns`  | leaf boxes: force the number of text columns of the body (1, 2 or 3). Default: chosen so the box is near `boxAspect` / its own `aspect`. `wrap` is the width of one column |
| `perRow`, `snake`, `order` | for `layout: "rows"`, see below |
| `layout`   | for a section or a box with children: `"rows"` (**recommended for sections**: children in spec order, left to right, wrapped into rows like text; the row width is chosen so the group comes near `aspect` : 1 and at most `maxWidth`; or fix it with `perRow`: a number or a list like `[3,4,4]`; `snake` (default `true`) runs every second row right to left so row-to-row arrows are short; `order: "flow"` reorders depth-first along the arrows instead of spec order), `"row"` (side by side, never folded), `"column"` / `"grid"` (stacked; when too tall they split into side-by-side stacks, `cols` fixes the count), `"flow"` (arrange by arrows; long strips fold into bands). Default: row when there are no arrows between the children, else flow |
| `cols`     | number of side-by-side stacks for `column` / `grid` |
| `fold`     | `false` to switch the automatic folding off for this box or section |
| `aspect`, `maxWidth` | per box / section override of the fold target (width : height, max width px) |
| `rank`     | force the column (0 = leftmost) within its container (`flow` layout only). A group with a ranked box is **not** folded automatically any more, so `aspect`/`maxWidth` do nothing for it; use `rows` instead of hand-placing |
| `row`      | force the order within its column (0 = top) (`flow` layout only) |
| `wrap`     | width of one text column of the body in px (default 420) |
| `width` / `height` | minimum size, rarely needed |

## Arrow (edge)

```json
{ "from": "vad", "to": "isSpeech", "label": "Output (0,1)", "style": "dotted" }
```

- `from` / `to`: any box id at any depth. A nested child can point to a box outside its parent.
  Never connect a box to its own parent. Being inside already shows that it belongs there.
- `label`: what flows along the arrow, or the condition (`True`, `No`, `Audio chunks`,
  `Only valid after isInSpeech = True`, `sets isInSpeech = false`). `\n` splits a long label onto two lines.
  Labels are drawn centred on the arrow (Excalidraw's native bound label). The builder picks the spot
  on the arrow where the label collides with nothing; never remove a label to get rid of a warning.
- `labelAt`: optional hint for where on the arrow the label goes: `"start"`, `"mid"`, `"end"` or a number
  0..1 along the path. Use `"start"` for the answer on a decision's outgoing arrows so the reader sees
  `True` / `False` next to the decision, and `"end"` for what arrives at a busy box.
- `stub`: `true` (or a tag string such as `"A"`) turns a far-apart link into two short arrows through named
  connector pills (`-> [A] Target` beside the source, `[A] from Source ->` beside the target); the label is kept on
  both. Use it for hand-overs, feedback and loop-backs instead of a 3000 px line. Pills do not count as boxes in the budget
- `accept`: reason string (kept on both halves of a `stub` edge). Accepts the build's warning about this arrow's length, detour, sharing a lane or hugging
  a frame border (listed as `accepted layout items`). Never hides arrows through boxes/text or overlapping labels
- Labels wrap by themselves at `labelWidth` px (default 230); several labelled arrows leaving or entering the same box get
  staggered `labelAt` positions unless you set it
- `style`:
  - `solid`: the main path (default)
  - `dotted`: parallel alternatives. Use it when one step fans out into cases that exist side by side
    (1 → 1.1 and 1 → 1.2) and only one of them carries on to the next step
  - `dashed`: conditional, optional, feedback or retry path ("only valid after…", "if it fails, retry")

All arrows come out as elbow arrows with one arrowhead at the end, attached to boxes at both ends.
Routing is automatic: arrows avoid boxes, headings and notes, leave and enter boxes at different points
when several share a side, prefer few bends, avoid running over each other, and stay out of containers
they do not belong to. Arrows that point backwards (to the left) are routed underneath as a loop.
An edge may connect boxes in different sections or at different nesting depths.

## Note (red)

```json
{ "for": "isAssertive", "text": "Why do we need 2 separate thresholds?" }
```

A note is drawn in red just above the box, left-aligned and narrower than the box so the top-right of
the box stays free for arrows (routing also treats notes as obstacles). Red is only for review notes,
open questions and TODOs, never for the flow itself. Several notes for the same box are stacked. Attach a
note to the box it is about. Good notes: an open question, a guessed or unmeasured constant, a comment or
doc that contradicts the code, a difference between an old diagram and the code, a behaviour that looks like a bug,
an `ASSUMPTION:` you could not verify.

## Full example

```json
{
  "sections": [{
    "id": "sr", "title": "Speech Recognition",
    "nodes": [
      {"id": "audio", "title": "Audio", "desc": "Raw mic input, 48kHz stereo"},
      {"id": "pre", "title": "Pre Processing", "desc": "Turns raw audio into what the VAD expects.", "children": [
        {"id": "fmt", "title": "Format Conversion", "desc": "Stereo → mono, 48kHz → 16kHz", "dashed": true},
        {"id": "chunk", "title": "Chunking", "desc": "576-sample chunks = 32ms each", "dashed": true}
      ]},
      {"id": "vad", "title": "Silero VAD", "desc": "LSTM model. Outputs a speech probability 0 → 1"},
      {"id": "isSpeech", "title": "isSpeech ?", "desc": "isSpeech = vadProbability >= 0.50"},
      {"id": "isAssertive", "title": "isAssertive ?", "desc": "Louder speech used for barge-in."},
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
