---
name: flow-diagrams
description: Draw VERY SIMPLE flow diagrams (built block by block with the tree workflow, also for concepts not coded yet) as Excalidraw files in Tejas's own hand-drawn house style — clean professional look (no sloppiness, Nunito font, single ink colour), elbow arrows with labels, boxes with a heading plus a short description, nested sub-parts, dotted lines for parallel alternatives and red only for review notes. Use this whenever the user asks for a flow, flowchart, pipeline, architecture, system or process diagram, wants to "draw", "map out", "visualise" or "explain with a diagram" how some code, service or process works, or mentions Excalidraw — even if they don't say "flow diagram" explicitly.
---

# Flow diagrams in Tejas's style

These diagrams explain a system to a team or client, or review a design. They must look **neat
and polished**, as if drawn carefully by hand in Excalidraw: ONE compact canvas, not a long
auto-generated-looking strip. Four rules are hard (**very simple to understand**, nothing hidden,
clean look, easy wording) — everything else is a strong default you can bend if the subject
genuinely needs it.

## Rule 0 — Very simple to understand (the owner's top complaint)

The owner has said many times that diagrams were **too hard to understand**. Simple beats complete
on the canvas; completeness lives in a doc next to it.
- A first-time reader must get the idea in **about one minute**.
- **Main spine: 5–7 boxes**, one straight line, left to right. **Whole canvas: about 10–18 boxes.**
  If you need more, the extra detail goes into the box (nested), into a tower above, or into a
  separate doc/diagram — never a longer spine.
- **Description: 1–2 short lines.** A story strip: one line. No paragraphs, no tables in boxes.
- **One example** carried the whole way (one patient, one code, one sentence).
- Before handing over, ask: "Could someone new explain this back to me in one minute?" If not,
  cut.
- **Simple is not vague.** The owner also rejected a diagram that was easy but said nothing
  concrete ("Find the file for each code"). Keep the SPINE short and the words plain, but put the
  real detail INSIDE each box as nested parts (2–5 per box, 1–4 short lines each): the real field
  names, file names, values and the one example (`currentState = "E" -> axis.md`). The reader
  follows the spine in a minute and reads the parts when they want the detail. When a plan or
  design doc exists, every part must trace to it.
- **Keep the nested parts.** Converting the parts into bullet lists was tried and rejected by the
  owner ("the nested boxes approach was correct ... it is getting difficult to understand"): the
  dashed sub-boxes group the detail so it can be scanned. Do not flatten them into lists. "Nothing hidden" (Rule 1) is satisfied by naming a thing once in plain words — it does not
  mean every field, enum or error code goes on the canvas.

## How the owner thinks (build the flow this way)

He never starts from a list of functions. He asks **"how does this work?"**, picks **one concrete
example** ("someone speaks: audio comes in"), and walks it step by step — what the data looks
like right now, and what happens to it next — until the example comes out the other end.

Build the spec the same way: trace the one example first, in order — each stop it makes is one box.
- A box is **one stage the example passes through**, not one function or one line of code. Depth
  inside a stage (sub-checks, a loop, a couple of fields) goes **inside the box** (nested
  children, or a longer description), not three extra boxes on the main path. A one-line guard or
  a single `if` is a line in a description, never its own box.
- Only split a stage into its own box when the example could visibly take a different path from
  there (a real decision, a real fan-out).
- **If the example starts life as a raw signal** (audio, bytes, a sensor reading), show it
  becoming what the next stage expects first — nested children, numbers worked out
  (`576 = 512 + 64 of context`) — before the first yes/no gate; a decision means little without it.

## The tree workflow — ALWAYS use it (the default, not an option)

Every diagram is built this way. Writing a whole spec in one go and running `build_flow.py` once is
**not allowed** except for editing a diagram that already exists. All four techniques are required:
1. **One block at a time** — add one block, connect it, `build --look` it, LOOK at the crop, then
   the next block. Never add several blocks before looking.
2. **Producers as towers above the box they feed** — anything that feeds a spine box (a file, a
   config, a list, a database) goes above it with `"side": "above", "anchor": <box>`. The spine
   stays one straight line.
3. **Visible open ends** — anything you cannot account for yet is `tree.py open-end` (red
   `from ? / to ?`). Never silently leave it out, never silently invent it.
4. **Branch agents** — each open end that is worth tracing is handed to a branch agent (max 3 at
   once). With code: `tree_driver.py`. In concept mode (below), or when the driver can't be used,
   start branch agents with the Agent tool, giving each the text of `scripts/tree_prompts/branch.md`
   with its placeholders filled (CODE = the docs/notes to read instead of code). They share the
   diagram only through `tree.py`.

## Concept mode — when the thing is not built yet

The owner often uses diagrams to **explore a new concept** or to figure out how something *will* be
made, before any code exists. Then there is no code to trace, and that is fine. Work out where the
truth comes from, in this order:
1. **This chat already has the context** (a plan, a design discussed, files written in this
   session) → use it. Best case.
2. **Documents the owner can point to** → if the chat doesn't have it, ASK: "Which documents
   describe this? Point me to them." Then read them.
3. **Nothing written yet** → ASK the owner before drawing, and propose a short plan for how you'll
   work it out (what you'll read, what you'll assume, which questions you need answered). Draw only
   after they allow it.
In concept mode:
- A box is a **planned stage**, not a function. Use stage keys in `functions` (`"stage:resolve"`)
  so `tree.py` still refuses duplicates. Put `(planned)` at the end of a description when the
  stage does not exist in code yet.
- Every claim comes from the chat or a named document; anything else is a red `ASSUMPTION:` note
  or an open end — never filled in from imagination.
- Branch agents get the document paths (and a short summary of the chat context) instead of a code
  folder.

### Tree commands

It is not "read the code, then draw". It is: **one function → one block → build → look at it →
find the consumer → arrow → next**. The state is a locked JSON file that several agents can use
at once, so branches can be traced in parallel without drawing anything twice.

```bash
python3 scripts/tree.py --dir flows/sr-tree init --section "Speech Recognition (iPad)"
python3 scripts/tree.py --dir flows/sr-tree add-block --json -      # title, desc, story, parts, functions, side, anchor
python3 scripts/tree.py --dir flows/sr-tree add-edge s1 s2 --label "window"
python3 scripts/tree.py --dir flows/sr-tree build --look s2         # prints a crop PNG — READ IT
python3 scripts/tree.py --dir flows/sr-tree update-block s2 --json - # fix a block after looking (side, anchor, desc, ...)
python3 scripts/tree.py --dir flows/sr-tree remove-edge s2 s3        # take out a wrong arrow
python3 scripts/tree.py --dir flows/sr-tree config --aspect 3.6     # spine wraps too early? widen
```

**Handing over on the owner's Excalidraw canvas** (only when asked; lessons from real mistakes):
- **Copy right before you paste.** Build with `--copy` immediately before Cmd+V — the clipboard
  can change in between (it once pasted chat text instead of the diagram).
- **Paste lands centred on the cursor.** Work out where the diagram will sit and click in empty
  space far enough from the owner's own drawings.
- **A box-selection takes everything fully inside it.** Keep the drag rectangle clear of the
  owner's work, and zoom in to check exactly what is selected before pressing Delete.
- **Never shift-click to fix a selection** — it added the owner's boxes instead of removing them.
  If a selection is wrong, Escape and select again.
- **Delete only your own pasted copy**, then check the owner's drawings are intact afterwards.
- **Adding to the owner's own arrangement** (e.g. tree frames on a diagram they rearranged by hand):
  never paste (it lands at the cursor) and never write localStorage directly (the open page can
  save its in-memory copy over it). Read the box positions from the canvas, compute the new
  elements locally from THOSE positions, then first copy localStorage `excalidraw` to a backup key,
  and add the elements through the page's own scene (`updateScene`, found via the React fiber of
  `.excalidraw`) with history on, so Cmd+Z undoes it. Change nothing that is already there; check
  the element count afterwards (before + added).

**Where to look: locally, always.** Every "look" is the local `build --look` crop PNG (cheap: one
small image, exact, no browser). Open Excalidraw in the browser only ONCE, at the very end, to hand
the finished diagram over (paste it with `--copy`) — and only if the owner asked for it. Excalidraw
keeps one canvas per browser, so a second tab is the same canvas: paste beside, never over, the
owner's own work.

`tree.py` refuses what would spoil the picture, and a refusal says what to do instead:
- the same function in two boxes → link the arrow to the box that already owns it (one function is
  one box, with two outgoing arrows if it feeds two places);
- a dotted arrow with no condition; a step past the depth cap (stop with `leaf`);
- any inconsistency in ids/edges.

Rules that follow from the owner's hand-drawn pictures:
- **Open ends are visible, never silent.** An input you cannot account for, or a second branch you
  are not following, is `tree.py open-end` (note + where to look). It draws a red
  `from ? (not traced yet)` marker until closed. The main agent carries on; a branch agent traces
  it and closes it with `--link <top box>`.
- **Reverse trees go above the box they feed** (`"side": "above"`, `"anchor": <box>`), stacking into
  a neat tower over the spine, so the main path stays one straight line. Producer → consumer arrows
  then come down short and vertical.
- **Outside the code stops with a leaf**: `tree.py leaf --anchor <box> --title "Microphone (hardware)"`.
- **Triggers are one line inside the box** ("runs every time a new window arrives"); only a
  behavioural trigger (a watchdog after 2.5 s of silence) earns its own small box.
- **Branches run in parallel**: `tree_driver.py` starts the main agent, hands each open end to a
  branch agent (max 3 at once, `--max-parallel`), and writes `DRIVER-REPORT.md`. Agents share boxes
  only through `tree.py`; nobody edits `tree.flow.json` by hand.
- `tree.py add-edge` styles mean: **solid** = both boxes receive it; **dotted + `condition`** = only
  one of them runs and the condition written on the arrow picks it (`t < 30 s` / `t > 30 s`);
  **dashed** = optional/feedback/retry.
- Known gap (2026-11-18): with a tower above a spine box, the router can still send an unrelated
  spine arrow through the tower; the warnings name it — use a `leaf`/reorder for now, and treat it
  as the next thing to fix in `build_flow.py`.

## The story

Beyond tracing an example in the abstract, give it a face: a real person's name, one real
utterance, and real numbers that come out the far end of the actual constants in the code — this
is what makes a reader believe the diagram instead of just reading it.

1. **Pick the example before you draw anything.** A person's name (default `"Tejas"`, change with
   the spec's top-level `"storyName"`), one short utterance ("Hi, how are you"), and its assumed
   size/length up front (seconds, characters) — mark any guess `ASSUMPTION: …`, same as any other
   value you couldn't derive from the code.
2. **Derive every number from the code's real constants, with the arithmetic shown**: not
   "becomes a batch of numbers" but `"Hi, how are you" (16 chars, ~1.1s @ 16kHz) -> 17,600 samples
   -> [2,4,5,24,5,...] -> cut into batches of 512 -> 35 batches`. If a box's own threshold/timer
   decides something for this example, show the real comparison (`1.1s < 12s max -> keeps going`).
3. **Carry the same example through every box on the main path.** Put it on a box with `"story"`
   (a string, or a list of lines) — it renders as plain text pinned to the box's bottom, same left
   margin as the description above it, prefixed with the story name (skip writing the name
   yourself; the renderer adds it unless your first line already opens with it). Skip a box only
   when nothing changes there, and **make every strip change from the one before it** — restate
   the example at this box's own stage, never repeat the previous strip verbatim.

`build_flow.py` counts coverage (`boxes with story: N of M`) in its report and treats a box's
`story` text the same as its `desc` for nothing-hidden purposes — a number that only exists inside
a story strip still counts as shown, but don't use the story as the *only* place a real threshold
appears; it illustrates the rule, the box's own title/description still states it.

## Layout the owner prefers (learned from the owner's own rearrangements)

Read `references/owner-lessons.md` before drawing — it is the running list of what the owner
changed by hand and the rule each change became. The layout ones, all automatic now:
- **Balance a hub.** When 3 or more producers feed one box, they alternate above and below it
  (`balanced hub:` in the report). Opt out with `"balance": false` on the hub.
- **Centre a fan-in.** A column of 3+ boxes that all feed one box sits with its MIDDLE box on the
  main line (`fan-in column centred:`), so the hub gets short, even arrows.
- **No empty gaps.** A tower wider than the box it hangs on pushes every later column right; the
  build warns (`towers make its column ... wide`). Fix by splitting or stacking the tower.
- **Compact canvas:** the finished canvas should come out about 1.8 : 1 with no blank corners. That
  comes from balancing and centring — keep the wrap target (`aspect`) at 2.4; lowering it to 1.8
  wraps the main line into several rows (tested: 0.7 : 1, 26 warnings).
- **A short main line never wraps.** A spine of 7 columns or fewer always stays one row
  (`SPINE_NO_WRAP`); only a longer chain wraps toward the target shape. Wrapping a short spine
  snaked it and tangled the hubs.
- **Group by source.** Put boxes whose content comes from the same place together (e.g. "from
  the catalogue" in one column, "not from the catalogue" around the hub), and say the source in
  the box's first words.
- **Examples are big:** the story line is drawn larger than the body text (SIZE_STORY).
- **Short lines inside parts:** keep each line of a part to about 40 characters, so the text never
  breaks in the middle of a phrase.

### Every change to the skill is a git commit
This folder is a git repository. After ANY change to SKILL.md, references/ or scripts/ (a rule, a
fix, a revert), run the self-test, then commit at once with a message that says what changed and
why (quote the owner's words when the change came from them). Then any earlier version can be
brought back with `git log` / `git checkout <commit> -- <file>` — the owner once wanted an old
version back and it was gone. Copying files into flows/skill-backups/ is no longer needed.
`flows/` is not tracked (large runs, and a company code snapshot). Commit locally only; pushing
to GitHub publishes the work, so push only when the owner asks.

### Learn from the owner's edits
After the owner rearranges a diagram by hand, look at the owner's version (a local export, or a few
zoomed screenshots), list what moved and why it reads better, and add a row to
`references/owner-lessons.md`. If the change is mechanical, turn it into a build rule in
`build_flow.py` / `tree.py` and re-check it on that diagram (before / after) — the way hub
balancing and fan-in centring were made. Never overwrite the owner's rearranged copy on the
canvas; save the new build as a new file and offer it.

## One colour per tree

When a diagram grows more than one tree (the main path plus branches traced by branch agents),
each tree gets its own colour so the reader sees which branch grew out of which. In the spec:
`"trees": [{"label": "TREE 1: main path", "nodes": [...]}, ...]` (colour optional; default
orange, green, blue, purple, teal; never red — red stays for review notes) and `"treeStyle"`:
- `"frame"` — a coloured dashed outline hugging each tree's boxes + a coloured label. Boxes, arrows
  and text stay black. (Recommended default: text stays easiest to read.)
- `"outline"` — each tree's boxes and arrows drawn in its colour; text stays black. An arrow
  between two trees takes the branch's colour.
- `"outline+text"` — like outline, and the text is coloured too.
**The owner chose `frame` (2026-11-24) — use it by default.** It must look good, not just be exact:
- **Calm outline.** The outline bridges the small gaps between neighbouring boxes of the same tree
  and ignores small steps; it only follows the shape where it really changes. build_flow.py does
  this (edges within 60px snap together, dips narrower than ~520px and steps under ~90px are
  filled) — but never so far that it covers another tree's box.
- **Labels never sit on anything.** A tree label goes in clear space next to its outline — never
  over an arrow, an arrow label, a box or another outline (it slides along the outline's edges and
  takes the first free spot).

## Rule 1 — Nothing hidden

Every function, flag, threshold, timer and piece of state that touches the flow must be visible
somewhere a reader can look — in a title, description, nested child, or story strip. Before
writing the spec, do a quick **inventory pass**: list every threshold/flag/env-var/timer found
while reading the code, then check each appears in the spec. This doesn't mean "one box per
thing" — related constants can live in one box's description, or as its nested children.

**State that counts across steps gets its own small box.** A counter, stopwatch or flag that
carries a value from one frame/step to the next (`voicedSeconds`, `hasAnnouncedStart`,
`isInSpeech`) is not "nothing hidden" if it only appears as a word in a sentence *or an arrow
label* — give it a nested child with its own per-step update rule, and an explicit line (or
arrow) for whatever resets it. **The test**: set now, read/reset somewhere else later → it's
state, box it, even if it also gates the next box. Only collapse it into a clause when it's
recomputed fresh right there and gates nothing beyond that one box (the gate-flag rule under
Arrows). **Two counters tracked together** (voiced/silence seconds) are two sibling dashed boxes
inside one small parent (`Stop Watches`), each with its own set/reset rule — one paragraph naming
both hides exactly which one resets where.

**Never trade nothing-hidden for clean-look.** Fix the *structure* instead (see Target shape) or
write it up as a limitation — never delete a box or drop an arrow just to silence a warning.

## Rule 2 — Clean look

No arrow drawn through a box or through text it isn't attached to. Few arrow-arrow crossings. No
line running along a box's own border, and no two parallel wires closer than a label's height.
Whitespace roughly even — no row or corner that's mostly empty. See **Target shape** and
**How to make one** below for how the tooling enforces this.

## Rule 3 — Wording: very easy words, plain name first

- **Vocabulary sheet**: if `~/.claude/VOCABULARY.md` exists, read it before writing descriptions
  and use the owner's own definitions. Terms not on the sheet still need a plain-English gloss.
- **Plain words before code, everywhere in the box — not only the opening line.** Lead every
  title and description with what a thing *does* in normal words; put the class/function name or
  env var *after*, in brackets (`Format Conversion (AVAudioConverter)` not `AVAudioConverter`).
  An API/internal-detail term dropped mid-description needs the same gloss right there, not just
  a bracket after it. Skip idioms too (`belt-and-braces`) — duller, literal phrasing reads faster.
  The first time a raw count or rate appears, gloss it in the reader's own units (`16kHz = 16,000
  readings a second`), not just the number.
- **Sentence case titles, not Title Case.** `Turn it into what the detector expects (16kHz
  mono)`, not `Turn It Into What The Detector Expects (16kHz Mono)` — capitalising every word
  reads as shouting at normal size; only the first word and real proper nouns/acronyms need it.
- **Short Q&A isn't only for red notes.** A plain-ink `Q … / A …` aside inside a box's own
  description is the easiest way to answer a "why" a reader would otherwise have to guess at.
  Save red for a question *you* can't answer (see Annotations below).

## Boxes

- Every box has a **heading**, then a **short description**: one or two lines, in plain words
  first (Rule 3). Real values and a tiny bit of code are welcome (`576 samples`). If there's more
  to say, the box needs sub-parts, not a paragraph. **Cap it at about 6 lines** once wrapped —
  `build_flow.py` warns right at the cap; split into a child box rather than riding it up to the
  warning. Never open with a bare function call (warned too); say what it does in words first,
  name it in brackets after — a ternary/formula with **no plain words at all** reads as a wall
  of symbols.
- Decisions are ordinary boxes whose heading is a question (`isSpeech ?`). Never diamonds. The
  arrows leaving them carry the answers (`True`/`False`).
- **Resolve every threshold check to a worked example — all of them, not just the obvious ones.**
  `vadThreshold = 0.50 → probability 0.72 ≥ 0.50 → True` beats `vadThreshold = 0.50` alone; a
  timer or retry count needs the same treatment (`maximumPending = 2 → a 3rd request waits`).
- **Compound checks get their own box.** When a result depends on two conditions together
  (`A AND B → result`), draw a small nested `A AND B ?` child rather than leaving the reader to
  infer it — even if the code's two flags resolve to the same value today.

**Sub-parts: nested vs child boxes.** Choose by asking whether the parts are pieces of this one
thing, or steps the flow passes through.
- **Nest** them (thin dashed boxes inside the parent) when they are internal pieces or
  ingredients of the parent (Pre Processing ⊃ Format Conversion, Chunking) — a nested box defaults
  to a thinner dashed outline with real clearance from its parent's own border, so it reads as a
  deliberate step-in, not a second frame around the first. **Stop at two levels** (parent → child
  → grandchild); flatten a deeper layer into its own sibling child box instead.
- Make **separate child boxes joined by arrows** when they are distinct stages the example's data
  actually moves through (Recording → Loudness Check → Transcription).
- Set `"layout": "column"` explicitly when children have no arrows between them but each has its
  own arrow to a different place — the `row` default packs them into one band and clips a middle
  child's exit.
- **Independent concerns watching the same input get their own lane**, side by side, instead of
  one chain — pin it with explicit `row`, including the hub itself. A one-off guard that just
  gates a single step stays on the main spine.

Big topics become **sections**: large frames with a centred title. **Default to sections once
past ~15-20 boxes** if there are a few visibly distinct stages — a flat `nodes` list that size
reads as one long wrapped strip; group it by stage yourself.

## Arrows

- Always **elbow arrows**, one arrowhead, attached to a box at both ends. An arrow leaving a
  nested child must still clear its own parent's title/description text — `build_flow.py` checks
  and routes around this.
- Put **text on arrows**: what flows along them, or the condition — most data/decision arrows
  need a label. Line style: **solid** = main path, **dotted** = parallel alternatives side by
  side, **dashed** = conditional/optional/feedback/retry.
- **Attach arrows at cardinal points.** "Cardinal point" is the owner's own way of naming it (not a
  strict term for boxes): the **middle of each of a box's four sides** — top, right, bottom, left.
  When the owner connects an arrow, those four points are where it goes. So:
  - **One arrow into a side** lands on that side's cardinal point (e.g. Block 3 below Stitch comes
    up into the middle of Stitch's bottom edge).
  - **Several similar boxes on one side** (a column of the same kind of thing, e.g. Blocks 2, 4, 6,
    all "from the catalogue") **share one cardinal point**: their arrows join and enter together.
  - **Different boxes side by side on one side** (e.g. Block 1 and Block 5 above Stitch, unrelated
    things) keep **their own straight, parallel arrows**. They could share one point, but the
    owner's call was that parallel looked better; keep that unless asked.
  - **Symmetric bus.** A fan-in column's arrows each leave their own box at the middle of its
    side, meet ONE shared vertical trunk, and enter the hub together; the middle box's arrow runs
    dead straight. A fan-out (one box to a column, e.g. "status ok" to Blocks 4 and 6) leaves from
    ONE point and splits at one junction — never two parallel lines side by side.
  - **One centre line.** Main-line boxes share one centre line (not one top edge), so every
    main-line arrow is a straight line, and the hub's centre is level with the fan-in's middle box.
  build_flow.py does all of this automatically: cardinal-point ends, one shared trunk per group
  (the first trunk position where every member's path is clear), and centre-aligned main line. If two edges genuinely share the same real-world
  outcome, merge them into **one edge with one label**; two *different* triggers keep their own label.
- Loop-backs go underneath, so they never cut through the main path. If the loop's real
  destination is the flow's own starting stage, give the give-up path its own small terminal box
  instead of one long arrow back across the whole canvas.
- A flag recomputed fresh right at the box that reads it, gating only that box, reads better as a
  short clause there than a dashed line sweeping in from elsewhere.

## Target shape

Aim for roughly what the owner draws by hand: **one canvas** that ends up about **1.8 : 1** (wrap target stays 2.4), **10–18
boxes** (Rule 0), arrows short. Past ~20 boxes is over-decomposition (see "How the owner thinks"),
not a layout problem — push detail into fewer, deeper boxes first. `build_flow.py` wraps a long
chain into rows toward this aspect automatically (each row packed to leave as little empty
canvas under its shorter boxes as the width budget allows), snaking alternate rows right-to-left
so the row-to-row connection stays a short local arrow instead of one wire back across the whole
canvas; only a connection that still can't stay short gets replaced with a connector-stub pair
(named "to"/"from" the other side). Trust the default before a large override, and read the
printed final size rather than eyeballing it.

If warnings remain, read each by name — it already says the fix (a hub wants a near-copy per
writer, a loop-back wants its target moved nearer its source, a narrow row wants a box moved
across the cut, a border-hugging or too-close-parallel wire wants rerouting or merging). Keep
sibling box sizes within roughly 2x of each other.

## Annotations and review notes

Red text (`#e03131`) is only for review notes: open questions, concerns and TODOs, never flow
elements. Keep each note to **one short clause**. **No project history on the canvas**: a date or
"since it was changed on request" belongs in `LIMITATIONS.md`/`ASSUMPTIONS.md`, not a note. For a
non-obvious decision, prefer a short **Q&A framing** over bare parameters.

**Questions for the owner, as red ASSUMPTION notes.** The owner usually isn't present while you
build. When you make a judgement call the code doesn't settle — write it as a red note
(`ASSUMPTION: …`, phrased as the question you'd ask him) instead of silently picking an answer.
Attach it to a node with `"notes": [{"for": "<id>", "text": "..."}]` — it renders right under
that box's own title, never floating above the canvas. Keep them few and short; prefer the flow's
first/last box over a busy mid-chain one.

## How to make one

Don't hand-write Excalidraw JSON. Elbow-arrow bindings, label positions and text sizing are easy
to get subtly wrong. Write a small spec instead and let the script lay it out.

1. **Understand the thing first**, example-first (see "How the owner thinks" and "The story").
   Keep the **nothing-hidden inventory** as you go. No code yet? Use **Concept mode** (chat
   context → documents the owner points to → ask the owner and propose a plan).
2. **Plan the structure**: sections (or none, for a small flow); boxes in flow order with their
   sub-parts, decisions and labelled branches; which checks need a worked example; which design
   reasons become a Q&A or an ASSUMPTION note; which boxes carry a `story`.
3. **Grow it with the tree workflow** (`tree.py init`, then one `add-block` → `add-edge` →
   `build --look` → look, per block; towers above; open ends; branch agents). `tree.py` writes the
   spec (`tree.flow.json`, format in `references/spec-format.md`) for you. Writing a spec by hand
   is only for editing an existing diagram. Plain words first (Rule 3); check the vocabulary
   sheet first.
4. **Build** it:
   ```bash
   python3 <skill-dir>/scripts/build_flow.py <name>.flow.json -o <name>.excalidraw
   ```
   It lays out the columns, routes the elbow arrows, runs the style check, and prints a **layout
   report**: final size/aspect/box/arrow counts, story coverage, then `layout warnings: N` — each
   naming the offender, its container, and an approximate `~(x,y)px` — jump straight there. Read
   every warning; it catches exactly the Rule 2/3 problems a glance at the picture misses.
   `--check file.excalidraw` checks style only.
5. **Look at it, every time.** Render and view it:
   ```bash
   python3 <skill-dir>/scripts/render_flow.py <name>.excalidraw   # dark mode, writes <name>.png
   ```
   If it warns the diagram is too big for one screenshot, it writes `--tiles` crops plus an
   overview automatically — look there first, then jump to the tile a warning's `~(x,y)px`
   points at. Fix the **structure**, not the content (see Target shape). One or two rebuild
   passes are normal; a couple of survivors after honest attempts is a limitation, not a failure.
6. **Hand it over** (see below).

## Where files go, how the user opens them, and editing later

Everything stays **local**: never upload, publish, or share the diagram online. Save
`.flow.json`, `.excalidraw` and `.png` together in a `flows/` folder in the current project
(unless named otherwise); give full paths. To open it: **paste into an existing canvas**
(safest) — build with `--copy`, click the canvas at excalidraw.com, press Cmd+V — or **open the
file** via excalidraw.com → menu → Open, which **replaces** their canvas (tell them to save their
own work first); never operate their tab yourself unless asked. To change an existing diagram,
edit the `.flow.json` and rebuild — don't patch the `.excalidraw` by hand. For a hand-drawn
`.excalidraw`, check it with `--check`; to restyle it, recreate its content as a spec.
