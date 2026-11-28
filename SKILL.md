---
name: flow-diagrams
description: Draw flow diagrams as Excalidraw files in Tejas's own hand-drawn house style — clean professional look (no sloppiness, Nunito font, single ink colour), elbow arrows with labels, boxes with a heading plus a short description, nested sub-parts, dotted lines for parallel alternatives and red only for review notes. Use this whenever the user asks for a flow, flowchart, pipeline, architecture, system or process diagram, wants to "draw", "map out", "visualise" or "explain with a diagram" how some code, service or process works, or mentions Excalidraw — even if they don't say "flow diagram" explicitly.
---

# Flow diagrams in Tejas's style

These diagrams are used in professional settings: to explain a system to a team or client
and to review a design. They must look **neat and polished**, as if drawn carefully by hand in
Excalidraw. They should not look sketchy or auto-generated. Every rule below comes from the user's
own hand-drawn diagrams and their explicit corrections.

## The style (what a finished diagram looks like)

**Appearance — neat above all**
- Sloppiness is always 0 ("architect"). Font is always **Nunito**. A sketchy look reads as
  unprofessional in front of a client.
- A single ink colour (`#1e1e1e`, which shows as light grey in dark mode), stroke width 2,
  rounded rectangles, no fills. The diagrams are viewed in dark mode.
- Sizes: section titles 70, box headings 20 (16 for nested parts), body text and labels 16.

**Boxes**
- Every box has a **heading**, then a **body that leaves nothing hidden**. These diagrams exist so
  that no detail is left implicit: the reader (and whoever is on call when it breaks in production)
  must be able to rebuild the behaviour from the diagram alone. Wording is free; the content is not.
  A box is finished only when it answers: **what is it, why does it exist, what are the exact values
  (with units), what state does it read or write, what happens in the edge case or on failure.**
  Use the spec fields: `desc` (plain-words meaning, define jargon), `exits` (outcomes that just end, one line each), `ledger` (on one box: the lifecycle of every flag), `state` (flags, counters, stopwatches
  it owns, who resets them), `code` (real or pseudocode with `//` comments), `example` (a worked
  number: `0.83 >= 0.50 → true`), `why` (the reason a threshold or step exists, as a question and answer).
  Long bodies are normal. Splitting into nested boxes is for structure, not for shortening.
- **Depth checklist.** Before a box is "finished", run it through all of these. Each unanswered
  item is a hidden detail, and hidden details become production incidents.
  1. *Plain words*: one or two sentences a newcomer understands; define every jargon word and unit
     (what "16 kHz" or "RMS" or "TTL" means, with a tiny worked example of the unit).
  2. *Code*: the real logic as code or pseudocode in `code`, in the order it executes, with `//` comments
     on each line that is not obvious. If the code has several checks in a sequence, write the sequence
     (check 1, check 2, ...) because the order is behaviour. Prose in `code` is wrong; prose goes in `desc`.
  3. *Worked example*: at least one with real numbers for every formula, comparison, threshold, window
     or counter (`0.83 >= 0.50 → true`), and one for the tricky case (the one that fires, and the one that doesn't).
  4. *Thresholds*: each value with its unit, where it lives (file:line or config name), its override and
     clamp if any, **why** it has that value, and whether it was measured or is a guess.
  5. *State ledger*: every flag, counter, stopwatch, cache, queue the box touches: who sets it, who reads
     it, who resets it and when (reset on end? on error? on restart?). Draw where it is reset as an
     arrow or a line in the box, not just where it grows.
  6. *Forced ends and caps*: max length/retries/time, what the cap does when hit (cut, drop, restart),
     and what is checked first when two ends collide.
  7. *Arm delays, grace periods, warm-ups, trims, defaults, fallbacks*: anything that makes the system
     ignore or delay input for a while, drop data, or substitute a value.
  8. *State passed between steps*: what exact data (type, size, unit) the next step receives and what it
     does not receive.
  9. *Failure paths*: what happens on error, timeout, missing input, a downstream refusal; is it silent?
  10. *Ownership and audit*: which component owns the decision; what is logged (and what deliberately is not).
  11. *Red review notes*: open questions, guessed or unmeasured constants, comments or docs that disagree
      with the code, behaviour that looks like a bug, and **anything that differs between the old diagram
      and the code** ("old diagram says X, code now does Y"). If you are unsure, say so in red instead
      of picking one version silently.
  The build prints `depth hints` for the mechanical parts of this list. They are **advisory**: each hint is a
  question to answer from the code, and "there is nothing to say here" is a valid answer. Write `"why": "n/a"`
  (or `"example": "n/a"`, `"code": "n/a"`, `"exits": "n/a"`; add a few words if you like, `"n/a: plumbing"`) to say you
  looked and nothing applies: nothing is drawn and the hint goes away. The checks cannot tell a real reason from a
  filler one, so you must not write text just to silence them:
  - **A `why` is a real reason or it is absent.** Real = names the failure it prevents, the incident, the
    measurement or the constraint behind the value. If the code and docs record no reason, write exactly that
    (`why: "No reason recorded in code or docs; looks like a guess."`) and add a red note with the question.
    That is the finding, and it is worth more than an invented reason. Do not add a `why` to plumbing boxes
    that have no tunable value.
  - **Say each fact once, where it belongs.** A value's reason lives in the box that owns the value; other boxes
    point to it ("see Silero VAD") instead of repeating it. The build flags near-identical `why`/`example` texts.
  - **Derive, don't decorate.** Every `example` is computed from the real constants of the box (show the
    arithmetic); every `why` comes from a code comment, a doc, a commit/incident, or your own reading of the code
    (say "my reading"). Never fabricate a number, a date or an incident.
  - **The old diagram's questions come with it.** If the hand-made diagram asks and answers a question ("Why do
    we need X if we have Y?"), the new box must ask and answer it too. Copy each such Q&A and each red question
    into a `why` or a note before you add your own.
- Decisions are ordinary boxes whose heading is a question, such as `isSpeech ?` or `Hangover ?`.
  Never use diamonds. The arrows leaving them carry the answers (`True` / `False`, `Yes` / `No`).
  **Every outcome of a decision is shown** (the hint for this looks at arrows, `exits` and the box's own code/else text; satisfy it with the real branches, never by writing outcome words into an arrow label): a labelled arrow when the flow continues somewhere, or an `exits`
  line inside the deciding box when the outcome just ends ("dropped silently, no log", "state = unavailable",
  "error shown to the operator"). A missing outcome is a hidden path; a whole extra box for a one-line ending is
  over-decomposition. Sequences of checks
  (A, then B, then C) are drawn as the chain of decisions with a labelled exit arrow for each, not as
  boxes joined by "next". A chained arrow still says what happens: `False: voiced 0.10 s < 0.16 s, check
  the next rule`, never just `Next`. Where a box emits an event, that is an arrow labelled with the event.
  **Flag lifecycles are not arrows.** Every flag, counter and stopwatch goes in one `ledger` box (rows: flag,
  meaning, initial value, `sets`, `resets`, `reads` = the boxes that do it, with `when`): the ledger lists the
  whole lifecycle in one place. Do not repeat it in the boxes (`state` says only what the box owns in a few words;
  the build adds no `Flags:` line unless the top-level `flagNotes: true` is set). Nothing is hidden and no 5000 px feedback line is needed. Draw a flag set/reset as an arrow
  only when the two boxes are next to each other and the arrow is short (under ~600 px). A box whose `state`
  says "reset by X" with neither a ledger row nor a short arrow shows up under `depth hints`.

**Sub-parts: nested vs child boxes**
Anything with parts gets either nested boxes or child boxes. Choose by asking whether the parts
are pieces of this one thing, or steps the flow passes through.
- **Nest** them (dashed boxes inside the parent) when they are internal pieces or ingredients of the
  parent. The reader should see one component and what it's made of. Examples from the user:
  Pre Processing ⊃ Format Conversion, Chunking; isAssertive ? ⊃ RMS of Loudness, Barge-In
  Threshold; Stop Watches ⊃ Voiced Seconds, Silence Seconds; Response Check ⊃ Word Check,
  Is Agent Active ?. Nested parts can still have arrows between them (Format Conversion → Chunking)
  and can point to boxes outside the parent.
- Make **separate child boxes joined by arrows** when they are distinct stages that data moves
  through, such as Recording → Loudness Check → Transcription.

Big topics (whole subsystems) become **sections**: large frames with a big title (left-aligned when the
frame is much wider than the title, so the title stays near the content), placed in rows. Arrows can go from a
box in one section to a box in another. The hand-made reference is **one big section** with all boxes in reading
order; do the same (`"layout": "rows"` on the section, see Layout) unless the subject really has independent subsystems,
in which case use 2 to 4 sections, each `rows`. Do not make a section per box group "to keep it tidy": every section
boundary is a place where arrows get long.

**Arrows**
- Always **elbow arrows** (right angles). Each has one arrowhead at the end and is attached to a box at both ends.
- Put **text on arrows**: what flows along them (`Audio chunks`, `Input (576 samples)`) or the condition
  (`True`, `Only valid after isInSpeech = True`). Most arrows that carry data or a decision
  should have a label. Obvious "next step" arrows can go without. Never delete a label to make a layout
  warning go away: the router and label placer avoid collisions on their own; if one still collides,
  restructure (see below). A label like "Checked next" or "Next" is empty; say what flows.
- Line style has meaning:
  - **solid**: the main path.
  - **dotted**: parallel alternatives. Step 1 fans out to 1.1 and 1.2, which exist side by side, and only
    one of them carries on to step 2. (Silero VAD → isSpeech ? and → isAssertive ? are dotted.)
  - **dashed**: conditional, optional, feedback or retry paths ("only valid after…", "if it fails,
    flag is reversed and the model retries").

**Layout**
- Flow runs **left to right**, from the input (usually a small box such as "Audio" or "User request") to the output.
- Loop-backs go underneath, so they never cut through the main path.
- **Layout modes (use `rows` by default).** Put the boxes of a section in **flow order** in the spec and set
  `"layout": "rows"` on the section: the boxes are placed in that order, left to right, and wrap into rows like text,
  so every arrow goes to the neighbour box or the row below (rows alternate direction, a "snake", so the arrow that
  leaves a row drops straight down; `"snake": false` for always left to right). Controls, all honoured and monotone
  (a larger value never produces more rows): `aspect` (target width : height of the section, default 1.5),
  `maxWidth` (row width limit, default 7500), `perRow` (a number, or a list like `[3, 4, 4]` for exact rows),
  `order: "flow"` (reorder by depth-first walk along the arrows instead of spec order). To move a box, move it in the
  spec. The older `flow` layout (the default when `layout` is omitted: columns by arrow depth, long strips folded
  into bands) is coarse: its columns are as wide as the widest box, and `aspect` / `maxWidth` can only choose where to
  fold, so they often change nothing. If you set `rank` on a box in a `flow` group, that group is **not** folded any
  more (the build says so under `shape`): `rank`/`row` and auto-folding do not mix, so pick one.
- **Box shape.** A dense box is not a tall strip: the build lays the body of every leaf box out in **1 to 3 text
  columns** (`wrap` px each, default 420; blocks desc / state / code / example / why / exits / each ledger row stay whole) and
  picks the count that brings the box near `boxAspect` (default 1.3 : 1). So a 1,200 character box becomes about
  1,000 x 700, not 700 x 1,100. Override per box with `columns: 1|2|3` or `aspect`; `maxColumns` and `boxAspect` at the
  top level. The `shape` report lists any box still taller than 1.6 x its width. Do not shorten text to make a
  box smaller; change `columns`, or merge/split boxes.
- Size: aim for a page of about 3 : 2 (the `shape` report prints the aspect and, per section, the fill). With
  25-40 dense boxes expect something like 7000 x 5000 px; that is fine because every box is read in tiles. If the
  build still warns about size, empty space or very long arrows, restructure: put the boxes in `rows` order, put
  a hand-over box next to the box it feeds, or cut a nested parent into child boxes. Size problems are almost
  always too many boxes/arrows (see *Size and decomposition*) or boxes far apart in the spec. Never shrink text or
  drop content to fit.
- Red notes sit above their box (left-aligned, narrower than the box) and the router treats them as
  obstacles, so arrows enter around them. Attach each note to the box it is *about*, not to a neighbour.

**Red is the user's review voice**
Red text (`#e03131`) is only for review notes: open questions, concerns and TODOs
("Why do we need 2 separate thresholds?", "We have to remove this block"). Never use red for flow
elements. Add red notes when the user asks for review comments. You may also add one when you
spot a genuine issue worth flagging while reading the code. Keep them few and specific.

## Size and decomposition (read before planning boxes)

The reference hand-made diagram (one big section) has about **25 boxes, 30 arrows**, about 6,000 characters of
text, arrows with a median length of ~300 px (the longest few ~1,300 px), drawn about 2.4 : 1. It is *dense per box
and modest in count*. A first attempt that came out as 70 boxes / 100 arrows / 6000 x 9000 px had every fact in it
and was still unusable: nobody can follow it, arrows run 5000 px, and the text is a speck. Depth lives inside
boxes; do not buy depth with more boxes or more arrows. Budgets (the build checks them and prints `budget`):
- at most **~36 boxes** per diagram and **~14 per section**; arrows about **1.3 per box**, at most ~45;
  at most 3 arrows longer than 1,500 px, **none of them in a bundle** (one source fanning out to several far boxes
  reads as bus lines under the boxes). The build counts them and says so; to fix, move the boxes next to each other
  in the spec, fan out to neighbours, or stub. A long arrow that is alone, labelled and clear is acceptable; a
  long arrow is never a reason to delete a label or content.
- **One box per stage the data passes through**, not per `if`. Merge:
  - a chain of guards or checks (A, then B, then C) becomes one box: `code` lists the checks in the order they run,
    `exits` lists what each failing check does. Draw the next stage as one arrow.
  - terminal outcomes that are a line or two (dropped, ignored, error, state set, "log only") become `exits` lines of the
    deciding box. A reaction with reasoning of its own (a rule, a number, an incident, a red question) stays a box even
    without an outgoing arrow; do not merge it to shorten the dead-end list (that list is only an `(info)`).
  - sibling flags, counters and stopwatches become one box (nested dashed parts, or a `ledger`).
  - a function's call/return plumbing (getter, wrapper, enum value) is a sentence, not a box.
- **Do not draw every relationship.** Who reads a value, who clears a flag, "see also": text or `ledger`, not arrows.
  Arrows are for the data path, the decision branches and events.
- **Far links use connector stubs.** If a hand-over or feedback arrow must exist but its ends are far apart, give
  the edge `"stub": true`: the build draws two short arrows through small named pills (`-> [A] Target`, `[A] from
  Source ->`), the way flowcharts use off-page connectors. A feedback or loop-back that would be a long line is
  always a stub.
- **Too much for one picture is two pictures.** More than ~36 boxes after merging: write a second `flow.json` for the
  second half (its first box is the hand-over input, named after the last box of the first). Two readable diagrams
  beat one wall. Never shrink text, never drop content.
- **Acceptable exceptions are explicit.** A long, detouring or border-hugging arrow that you judge necessary gets
  `"accept": "reason a reader would accept"` on its edge (also on a `stub` edge: both halves carry it); the build lists
  it under `accepted layout items`. Arrows through boxes/text and overlapping labels can never be accepted. Using `accept` on more than ~8% of arrows is flagged.
- **No searching.** Write the spec by hand (an editor, not a generator script) in the output folder next to the
  inventory. Do not write a script that generates the spec, and do not search or randomise layouts (shuffling
  `rank`, `row`, `cols`, orders, seeds, "try 50 and keep the best"). The layout is deterministic: a warning is a
  structural message ("these two boxes are far apart", "too many boxes"), so change the structure (merge,
  stub, move a box next to the box it feeds in the spec, split) and rebuild. The build is deterministic: the same
  spec gives the same picture every time, and changing one edge moves only what it must. Plan for 3-5 builds in total.

## How to make one

Don't hand-write Excalidraw JSON. Elbow-arrow bindings, label positions and text sizing are
easy to get subtly wrong, and those are exactly what make a diagram look sloppy. Write a small
spec instead and let the script lay it out.

1. **Build a source inventory first (mandatory, before any spec).** Read the actual code and docs
   end to end; never work from a summary or from memory. Write `<name>.inventory.md` listing, per step:
   inputs and outputs (with types and units); every constant and threshold with its value and where it
   is defined (`file:line`); every piece of state (flags, counters, stopwatches, caches, queues): who
   sets it, who reads it, who resets it, and when; ordering of checks; caps and forced ends (max
   length, max retries); timeouts, fallbacks and error paths; what is trimmed, dropped or defaulted;
   who owns each decision; what is logged or audited; and the things that would go wrong in production.
   **Tag the lines** so `--coverage` checks what matters. Facts a reader must see (values with units, env vars, flags,
   thresholds) need no tag. Private implementation names (type names, helper functions, file names) are not required in
   the diagram unless you mark the line `[show]` (or a heading `## ... [show]` for everything under it). A line you
   deliberately leave out gets `[skip: reason]` (e.g. `- logging helper names [skip: plumbing, no behaviour]`); the
   reason is your hand-over note. Do this while writing the inventory, not at the end.
   If there is an existing hand-made diagram of the same subject, it is the ground truth for depth and
   style: dump all its text with `python3 <skill-dir>/scripts/scene_text.py old.excalidraw --list-regions`
   then again with `--bbox` per region, read every block (including red ones and arrow labels), run it once more with `--stats` (same `--bbox`) to get the reference's
   box/arrow counts, arrow lengths and size: that is your size budget, and add an
   "Old diagram" section to the inventory: every block marked kept, moved, replaced or removed.
   Where the old diagram and the code disagree, the code wins in the boxes and the disagreement becomes
   a red note. The old diagram's level of explanation (plain-words meaning, pseudocode, numeric examples,
   the *reason* for each threshold, the review questions) is the minimum for the new one.
   Nothing may disappear silently. Every fact in the spec must trace to the inventory; a fact you could not
   verify gets a red note `ASSUMPTION: ...`, never a confident box.
2. **Plan the structure** before writing JSON:
   - the sections (one per subsystem), or no sections for a small flow
   - the boxes in each section, in flow order, and which ones have sub-parts (nested or child boxes?). Count them
     against the budget above *now*, before writing JSON; merge until you are inside it.
   - the decisions (`… ?`) and their branches (arrow or `exits`)
   - the flags/counters (they go in one `ledger` box) and the far-apart links (they become stubs)
   - which fan-outs are parallel alternatives (dotted) and which paths are conditional or feedback (dashed)
3. **Write the spec** as `<name>.flow.json`. The format is in `references/spec-format.md`;
   read it the first time. Fill `desc`, `state`, `code`, `example` and `why` wherever they apply; a box with only a title and a one-line desc is a gap, but a made-up `why` or `example` is worse than none (see the rules under the depth checklist).
4. **Build** it:
   ```bash
   python3 <skill-dir>/scripts/build_flow.py <name>.flow.json -o <name>.excalidraw --coverage <name>.inventory.md
   ```
   The script lays out the sections (wrapped into rows, ordered by their cross-section arrows), routes every
   elbow arrow around boxes and text with an obstacle-aware router, places labels where nothing collides,
   and runs five checks (`shape`, `budget`, then the three below): the style check (no sloppiness, Nunito, elbow arrows, bound ends, single ink
   colour), **layout warnings** (arrows through boxes or text, overlapping labels, arrows on top of each
   other, text spilling, diagram too wide) and **depth hints** (advisory: thin boxes, numbers without example,
   thresholds without why, decisions with missing branches, prose in `code`, vague labels, no review notes).
   `--coverage` additionally lists every number with a unit, decimal, env var and every `[show]` identifier of the
   inventory that appears nowhere in the diagram (matching is normalised: `30.0 s` = `30 s` = `30s`, `160ms` =
   `0.16 s`, a code expression counts when all its identifiers are present; `[skip: reason]` lines are left out, and
   unmarked private identifiers are only counted, not demanded) and the inventory lines whose words mostly do not
   occur in the diagram. Use `--check file.excalidraw` to style-check any existing file.
5. **Look at it.** (The build always prints a `layout warnings:` line, `0` when clean; if you do not see it, the build did not finish.) Render and view with the Read tool:
   ```bash
   python3 <skill-dir>/scripts/render_flow.py <name>.excalidraw --tiles   # dark mode, <name>.png + <name>.tiles/
   ```
   It needs `playwright` (with chromium) and `pillow`. If `import playwright` fails, make a venv:
   `python3 -m venv /tmp/venv && /tmp/venv/bin/pip install playwright pillow` and run the script with it.
   The render sizes itself to the diagram and lowers the scale if needed (headless Chromium renders blank
   past ~8200 px, PIL refuses huge images). The overview PNG only shows the shape: **read the tiles**
   (1500x1100 px crops at readable size, 10% overlap) one by one and check, per tile: arrows through text,
   overlapping text, labels away from their arrow, cramped labels, red notes covering arrow entries,
   text spilling out of a box, arrows routed the long way round, a wall of text with no structure.
   The overview PNG is lossy when the diagram is large (the render says when the scale was lowered); the tiles are always at full size.
   Look at **every** tile, not a sample; tiles with only empty frame are not written. Also look at the overview
   for shape: big empty areas in a frame, one very long arrow, a title far from its content mean the packing is
   bad. Treat every layout warning as a bug and rebuild until there are none, except an arrow you knowingly `accept` with a reason (see Size and decomposition). Fix problems in the spec
   (reorder boxes in the spec, `columns`/`perRow` for a box or section, split a long box, move a part between nested and child, set
   `labelAt` on an edge, give a note to a different box), never by deleting content. Do not hand-place with `rank`/`row`
   unless you must: it switches the automatic folding of that group off. Expect 2-4 passes.
6. **Coverage check.** Run the `--coverage` list, then walk the inventory line by line (and the old
   diagram's blocks) and confirm each item appears in the diagram. Anything left out is either added or
   listed in the hand-over with the reason. Report every assumption and every red note to the user.
   Then do the **ground-truth walk** if an old diagram exists: take its text blocks one by one (from the
   `scene_text.py` dump) and write where each one now lives; every flag-set/reset arrow, True/False branch,
   worked example, plain-words definition, "Q:" and red note of the old diagram must be found in the new one.
   Finally re-read each box against the depth checklist: if a newcomer could not rebuild the
   behaviour, or a reviewer could not see what is uncertain, the diagram is not finished.
   In the hand-over, list each `depth hints` item you knowingly left, with the reason.
7. **Hand it over** (see below).

## Where files go and how the user opens them

Everything stays **local**: never upload, publish or share the diagram to any online service
(no excalidraw.com share links, no live collaboration, no Artifacts). Save the `.flow.json`,
`.excalidraw` and `.png` together. Use a `flows/` folder in the current project unless the user names a
place, and give the full paths.

To open the diagram, the user can use either of these. Both stay in the browser and nothing is uploaded:
- **Place below an existing scene**: `--below <scene.excalidraw>` offsets the diagram under the
  existing elements (the scene file is not modified). Combine with `--copy` to paste.
- **Paste into an existing canvas** (safest): run the build with `--copy`. It puts the diagram on the
  clipboard in Excalidraw's format. Then click the canvas at excalidraw.com and press Cmd+V.
  This adds the diagram next to what's already there.
- **Open the file**: excalidraw.com → menu → Open → choose the `.excalidraw` file. Warn the user that this
  **replaces** whatever is on their current excalidraw.com canvas. Their hand-drawn work lives only in
  that browser's storage, so they should save it first (menu → Save to…) or use the paste route.

Don't operate the user's Excalidraw tab yourself unless they ask. If you do, never clear or
overwrite their existing canvas.

## Editing an existing diagram

If the user wants changes to a diagram made with this skill, edit its `.flow.json` and rebuild.
Don't patch the `.excalidraw` by hand. If they only have an `.excalidraw` file (for example one they drew), you
can still check it with `--check`. To restyle or extend one, recreate its content as a spec.
