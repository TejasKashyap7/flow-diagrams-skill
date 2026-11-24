# Owner lessons — what the owner changed by hand, and the rule that came out of it

**APPROVED LOGIC (2026-11-24):** the owner approved the layout and drawing logic as of git tag
`approved-2026-11-24` — nested parts, hub balancing, fan-in centring, one centre line, cardinal
points, symmetric shared trunks, short spines never wrap, big examples. Treat it as the baseline:
change it only when the owner asks, and if a later change makes things worse, go back with
`git checkout approved-2026-11-24 -- <file>`.

Read this before every diagram. Add a row whenever the owner rearranges or corrects a diagram
(see SKILL.md "Learn from the owner's edits"). Newest first.

| Date | What the owner did / said | Rule (and where it now lives) |
|---|---|---|
| 2026-11-24 | Chose tree style "frame". Then: "text don't get in between" (TREE 3 label sat on an arrow label) and "no need of so much detailing between adjacent boxes of same tree ... it needs to look good". | Default treeStyle = frame; calm outlines (snap edges, fill dips/steps, never over another tree); labels placed in free space only. |
| 2026-11-24 | Compared their drawing with mine: their fan-in arrows meet one trunk and the middle one is straight; their "status ok" pair leaves from one point and splits. Mine had two trunks, a wiggling middle arrow and two parallel lines. | Symmetric bus + one centre line for the main line (SKILL.md "Arrows"; build_flow.py route() and layout_group()). |
| 2026-11-24 | "I attach arrows to cardinal points" (middle of each side): Blocks 2/4/6 joined at one point on Stitch's left; Blocks 1 and 5 kept separate parallel arrows on top; Block 3 into the bottom middle. | Cardinal-point rule in SKILL.md "Arrows"; automatic in build_flow.py route(). Replaced the old "stagger arrows on the hub" rule. |
| 2026-11-24 | (found while fixing the nested boxes) The spine flipped between one row and a snake whenever boxes got narrower. | A main line of 7 columns or fewer never wraps (SPINE_NO_WRAP in build_flow.py). |
| 2026-11-24 | Asked "why so many nested boxes?"; after seeing them flattened into bullet lists: "the nested boxes approach was correct", reverted. | Keep nested parts (2-5 per box). Do not flatten into bullets. SKILL.md "Keep the nested parts". |
| 2026-11-24 | Moved Block 3 from the row above "Stitch" to below it (1 and 5 stay above). | 3+ producers on one side of a hub alternate above / below. Automatic in build_flow.py (`balanced hub:` in the report). |
| 2026-11-24 | Lined "Stitch" up with Block 4, the middle of the 2/4/6 input column. | A column of 3+ boxes feeding one box: middle box on the main line. Automatic (`fan-in column centred:`). |
| 2026-11-24 | Pulled "Agent speaks" and the voice path in next to "Stitch"; whole canvas ~1.8:1. | Finished canvas ~1.8:1 via balancing (wrap target stays 2.4 — lowering it wraps the spine); a tower wider than its box is warned (`towers make its column ... wide`). |
| 2026-11-24 | "Examples are very small, they need to be bigger." | Story text is SIZE_STORY = 20 (body 16). |
| 2026-11-24 | "Blocks 1, 3, 5 are not related to the catalogue." | Group boxes by where their content comes from; say the source in the first words of the box. |
| 2026-11-24 | "A lot of information missing, you vaguely mention things." | Simple is not vague: short spine, real names and values inside the boxes as parts. |
| 2026-11-24 | "The first paragraph is shrunk and looks off." | Text re-wraps to the box's real width (build_flow.py). |
| 2026-11-24 | "It's very tough to understand" (said many times). | Rule 0: about one minute to get the idea; spine 5-7 boxes. |
