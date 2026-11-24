#!/usr/bin/env python3
"""Build an Excalidraw flow diagram in the house style from a small JSON spec.

Usage:
    python3 build_flow.py spec.json -o out.excalidraw [--copy]
    python3 build_flow.py --check some.excalidraw

The spec describes WHAT is in the flow (sections, boxes, nesting, arrows, labels);
this script decides WHERE everything goes and emits Excalidraw JSON that always
follows the style rules (elbow arrows, Nunito, roughness 0, single ink colour,
transparent rounded boxes). See ../references/spec-format.md for the spec format.

--copy also puts the elements on the macOS clipboard in Excalidraw's clipboard
format, so they can be pasted (Cmd+V) into an existing canvas without replacing it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------- style constants
INK = "#1e1e1e"
RED = "#e03131"  # reserved for review notes only
FONT = 6  # Nunito
LH = 1.25
SIZE_SECTION = 36
SIZE_TITLE = 20
SIZE_CHILD_TITLE = 16
SIZE_BODY = 16
SIZE_STORY = 20  # the "Example:" story lines — bigger than the body on purpose (owner, 2026-11-24:
                 # "examples are very small, they need to be bigger")
SIZE_LABEL = 16

PAD = 28  # inner padding of a box (24 -> 28: visual-diff #8 — nested content reads lighter now
           # that it's thin+dashed by default, so it can afford a touch more breathing room)
HEAD_GAP = 12  # heading -> description
CHILD_GAP = 32  # header -> nested children block (28 -> 32, same reasoning as PAD)
SECTION_PAD = 70
SECTION_TITLE_GAP = 50
WRAP = 300  # description wrap width (px)
CODE_MAX = 560  # code-ish lines may grow the box up to this before wrapping
MIN_W = 180
COL_GAP_MIN = 150
ROW_GAP = 60
NESTED_ROW_GAP = 24
SECTION_GAP = 260
ARROW_GAP = 4  # distance between arrow tip and box edge
# Deterministic by construction: the same spec must produce byte-identical output on every run
# (the tree workflow rebuilds the same growing spec dozens of times and diffs/renders it, so a
# timestamp that changes every second would make every rebuild look like a change). Element
# seeds are already md5-derived from the element id; this is the last wall-clock input.
NOW = 1_735_689_600_000  # 2025-01-01T00:00:00Z, fixed

# ---------------------------------------------------------------- the tree workflow (SKILL.md)
# A reverse tree (the producers of a box, traced backwards) must sit ABOVE the box it feeds and
# merge down into it, instead of being strung out to its left on the main left-to-right path —
# that is how the owner draws it by hand, and it is what keeps the main path a straight, readable
# spine. A node with "side": "above"/"below" is a *satellite*: it leaves the normal column
# ranking entirely and is stacked directly over (or under) its anchor box, recursively, so a
# whole backward trace becomes a neat little tower with short arrows coming down.
SAT_GAP = 110       # vertical gap between a satellite box and the box it feeds (room for the
                    # arrow plus its own label, same budget a wrapped row's gutter uses)
SAT_COL_GAP = 110   # horizontal gap between two satellites sharing one level of a tower
LEAF_PAD = 18       # a leaf box (hardware, user action, remote server, "continue here") is small
LEAF_MIN_W = 150    # and plain: one short line, thin solid border, no story strip
OPEN_MARK_TEXT = "from ? (not traced yet)"   # red marker for an open INPUT end
OPEN_MARK_TEXT_OUT = "to ? (not traced yet)"  # ...and for an open OUTPUT end
OPEN_MARK_ARROW = 44  # length of the short red arrow between the marker text and the box
OPEN_MARK_GAP = 8

# ---------------------------------------------------------------- nested-box visual weight
# visual-diff.md #1-#3: round 7's worst fault wasn't geometry, it was every box at the same solid,
# strokeWidth-2 weight regardless of nesting depth — a solid box nested directly inside another
# solid box reads as "drawn twice" (a frame around a frame). The owner's own hand-drawn reference
# never does this: only the outermost box of a cluster is a heavy solid line; everything nested
# inside it is a thinner dashed line. Make that the *default*, not advice a spec author has to
# remember — a node with a parent (depth > 0) is dashed + thin unless it explicitly opts out.
NESTED_STROKE_W = 1  # depth-0 / section boxes stay at 2 (see check())
STORY_NAME_DEFAULT = "Tejas:"
# small1 review, visual fault #7/#10/#6: the story used to be its own dashed rounded box
# pinned inside the parent box — on top of nested children already defaulting to dashed
# (see NESTED_STROKE_W above), that made *every* box with a worked example grow a second
# dashed frame, so the dashed look repeated everywhere instead of marking one deliberate
# nesting step. It also used a smaller inset (10px) than the box's own text (PAD), so the
# strip's left edge didn't line up with the title/description above it, and on a tight box
# (e.g. "Silence Ends It?") the strip's own border ran close enough to the box's that it
# read as crowding the corner. Top rule #5 from the review: "one line of plain text inside
# the box, not a bordered strip." Dropping the box and reusing PAD as the inset fixes all
# three at once — the story is now exactly like the description, just pinned to the bottom.
STORY_GAP = 20          # gap between the box's own content and the story text above it
STORY_INSET = PAD       # same left/right margin as the title/description, not a smaller one

# ---------------------------------------------------------------- aspect-wrapping / warnings
TARGET_ASPECT_DEFAULT = 2.4  # the WRAP target: how wide the main line may get before it wraps into rows.
                             # Do not lower it to get a compact canvas — 1.8 made the spine wrap into
                             # several rows (0.7:1, 26 warnings, 2026-11-24 test). The compact ~1.8:1
                             # result comes from hub balancing + fan-in centring instead.
WRAP_ROW_GAP = 130  # vertical gap between wrapped rows (room for the down-and-over elbow + label)
RENDER_SCALE_DEFAULT = 2  # render_flow.py's own default --scale
RENDER_CEILING = 15_500  # mirrors render_flow.py's SCREENSHOT_CEILING (Chromium's real ceiling
                          # is ~16,384px; render_flow.py already backs off before that)
# Bug fix: this used to be a flat 12,000px check against the raw, unscaled canvas size — but
# render_flow.py screenshots at `--scale 2` by default, so the real ceiling for a one-PNG render
# is RENDER_CEILING/2 = 7,750px, not 12,000px. A canvas between 7,750 and 12,000px wide printed no
# warning here at all, then silently got auto-tiled at render time anyway (run10 LIMITATIONS #4: a
# 46-box, 11,494px-wide build had a clean `build_flow.py` report but still forced an 18-tile split
# — the one render-size signal that exists wasn't visible until after a full render pass).
WIDTH_WARN = RENDER_CEILING / RENDER_SCALE_DEFAULT  # 7,750px
ASPECT_WARN = 4.0  # width:height beyond this reads as a "long strip", not a canvas
EMPTY_WARN_RATIO = 0.40  # a row/strip whose boxes cover less than this fraction of its own
                          # bounding box is "mostly empty" (reviewer rule: no dead whitespace)
BAND_WIDTH_RATIO_WARN = 0.6  # a wrapped row whose own content is narrower than this fraction of
                          # its widest sibling row leaves a blank corner the same way, but
                          # EMPTY_WARN_RATIO above can't see it: that check only measures a row's
                          # packing density *inside its own* bounding box, so one small, tightly
                          # packed row (e.g. a lone section alone in row 2 of a 2-row wrap) scores
                          # as "100% full" while most of the canvas width next to it still sits
                          # empty — run9 LIMITATIONS #1's unsolved "empty bottom-right corner":
                          # a Recording section alone in row 2, far narrower than row 1's three
                          # sections, with nothing naming the gap. This check compares row widths
                          # against each other instead of each row against itself.
DESC_LINE_WARN = 6  # a box description wrapping past this many lines is a run-on paragraph,
                     # not "one or two lines" (Rule 3) — split it into a child box or a note.
                     # Lowered from 9, then 7: reviewer feedback (run6) found 6-9 line boxes
                     # already read as dense run-on prose, short of the skill's own "~6 lines"
                     # target; round 7's review (visual-diff.md #4) still found round-7 boxes
                     # denser than the owner's hand-drawn ones at the 7-line threshold — warn
                     # right at the stated cap instead of one line past it.
LONG_LOOPBACK_RATIO = 0.5  # a loop-back (target left of source) whose routed path spans more than
                            # this fraction of the whole canvas width reads as "one return line
                            # drawn across the entire diagram" — the same single-hub problem the
                            # aspect-wrap DP already tries to avoid, just not caught by it when the
                            # loop-back is the only thing crossing the seam. Move the box nearer its
                            # writer/reader; never delete the edge just to silence this (Rule 1).
LANE_STEP = round(SIZE_LABEL * LH) + 14  # >= one label's own height, so two edges staggered
                        # onto adjacent lanes across the same row-gutter or loop-back corridor
                        # never stack their labels on top of each other. Was a flat 14/18px —
                        # smaller than one label line (SIZE_LABEL*LH≈20px) — which is exactly why
                        # run7's review found "Ended"/"Sustained"/"True (dropped)" overlapping at
                        # a row-wrap gutter: the staggered lanes were closer together than the
                        # labels sitting on them.
NEST_DEPTH_WARN = 2    # a box nested this many levels inside its top-level/section ancestor is
                        # the most a reader should have to peel back (parent > child > grandchild);
                        # a great-grandchild reads as a wall of tiny boxes at overview scale
                        # (run7 review, clean_look rule 8). Flatten a deeper layer into its own
                        # sibling child box instead of nesting it further.
LONG_WIRE_PX = 1500    # a routed wire straight-line longer than this, crossing a band with no
                        # other box along the way, reads as "one trunk line across empty canvas"
                        # (visual-diff #5) rather than a short arrow between neighbours — named so
                        # a builder moves the boxes closer instead of leaving the long line.
STUB_LEN = 46           # length of each half of a connector-stub pair (see make_stub_pair) —
                        # short enough to sit entirely inside a wrapped row's own gutter
                        # (WRAP_ROW_GAP=130, ROW_GUTTERS always >= that), so it can never collide
                        # with the next row's boxes by construction.
MIN_PARALLEL_GAP = 16   # two parallel, overlapping arrow segments from *different* edges closer
                        # than this (about one label-line's worth of air) read as one thick line
                        # or a label-stacking hazard even before either label is actually placed
                        # (visual-diff #10) — distinct from the overlapping-*label* check below,
                        # which only fires once two labels are already drawn.
BORDER_HUG_TOL = 6      # an arrow segment within this many px of a box edge it isn't attached to,
                        # running parallel to it for BORDER_HUG_MIN_LEN or more, reads as "riding
                        # the border" rather than routed through open whitespace (visual-diff #9).
BORDER_HUG_MIN_LEN = 40
HUB_WRITER_MIN = 3     # a box fed by at least this many other boxes...
HUB_SPAN_RATIO = 0.5   # ...whose horizontal spread covers at least this fraction of the canvas...
                        # ...is a converged-on status/state hub, not a normal join — the long
                        # arrows reaching it from across the diagram are exactly what turns into
                        # routed-through-box and crossing warnings (run6 LIMITATIONS #1: a
                        # `listeningState`-style box written from 4 far-apart places). The fix the
                        # skill already points at is a per-writer near-copy with a tying note, not
                        # rank/via nudging — flag it by name so a builder reaches for that first.
CODE_FIRST_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*\(")  # desc opening with a bare call/identifier,
                                                            # e.g. "stopAgentSpeechForBargeIn(): ..."
SPINE_NO_WRAP = 7  # a top-level chain of this many columns or fewer always stays one row
TARGET_ASPECT = TARGET_ASPECT_DEFAULT  # set once per run from CLI / spec in main()/build()
STORY_NAME = STORY_NAME_DEFAULT  # set once per run from the spec's own "storyName" in build()
BAND_RECORDS: list[tuple[str, list[str]]] = []  # (label, [top-level item ids]) for the emptiness check
WRAPS: list[tuple[str, int, list[str]]] = []  # (wrap group key, band index, [item ids]) for row gutters
ROW_GUTTERS: list[tuple[float, float]] = []  # absolute (y0, y1) gaps between wrapped rows — kept clear


# ---------------------------------------------------------------- text metrics
def _cw(c: str) -> float:
    """Approximate Nunito advance width as a fraction of font size (slightly generous)."""
    if c == " ":
        return 0.27
    if c in "il.,:;|!'`":
        return 0.27
    if c in "mwMW@%":
        return 0.86
    if c in "{}()[]":
        return 0.36
    if c in "→←↑↓⇒":
        return 1.0
    if c.isupper():
        return 0.68
    if c.isdigit():
        return 0.58
    return 0.54


def text_w(s: str, size: float) -> float:
    return max((sum(_cw(c) for c in line) * size for line in s.split("\n")), default=0)


def is_code(line: str) -> bool:
    return line.startswith(("  ", "\t")) or any(ch in line for ch in "{};=<>") or "->" in line


def _tokenize(line: str) -> list[str]:
    """Split on spaces like str.split(), except a `(...)` span counts as one
    token even if it has spaces inside it (`(speechSustained ?)`). Plain
    word-wrap used to split exactly inside a trailing parenthetical code name
    — "(speechSustained\n?)" instead of wrapping before the whole "(...)" —
    which the reviewer called out by name (run10 review, difference #8).
    A code name belongs together or on its own line, never torn at the `?`."""
    tokens: list[str] = []
    cur = ""
    depth = 0
    for ch in line:
        if ch == "(":
            depth += 1
            cur += ch
        elif ch == ")":
            depth = max(depth - 1, 0)
            cur += ch
        elif ch == " " and depth == 0:
            if cur:
                tokens.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        tokens.append(cur)
    return tokens


def wrap(text: str, size: float, maxw: float) -> list[str]:
    out: list[str] = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        limit = CODE_MAX if is_code(line) else maxw
        if text_w(line, size) <= limit:
            out.append(line)
            continue
        indent = line[: len(line) - len(line.lstrip())]
        cur = indent
        for word in _tokenize(line):
            trial = (cur + " " + word) if cur.strip() else indent + word
            # bug fix: this used to check against the narrow `maxw` even for a code-ish line,
            # which silently threw away the generous CODE_MAX allowance the instant a code line
            # was *too* long to fit on one line unwrapped — exactly the case CODE_MAX exists for.
            if text_w(trial, size) <= limit or not cur.strip():
                cur = trial
            else:
                out.append(cur)
                cur = indent + word
        out.append(cur)
    return out


def block_h(lines: list[str], size: float) -> float:
    return len(lines) * size * LH if lines else 0


def suggest_wrap(desc: str, current: float) -> int | None:
    """A past-cap description warning used to just say "split it" with no sense of whether a
    wider `wrap` would even help (run8 LIMITATIONS #3: several boxes needed 2-3 blind rounds of
    shortening text *and* guessing a wider wrap before dropping under the line cap). This re-runs
    the same deterministic `wrap()` measurement at a few wider candidate widths — not a layout
    trial loop, just text metrics already computed elsewhere — and returns the first width that
    gets the description under the cap, or None if widening alone can't do it (genuinely needs
    splitting)."""
    target = DESC_LINE_WARN - 1
    for w in range(int(current) + 40, CODE_MAX + 1, 40):
        if len(wrap(desc, SIZE_BODY, w)) <= target:
            return w
    return None


# ---------------------------------------------------------------- tree colours
# One colour per tree, so a reader sees which branch grew out of which (owner, 2026-11-24).
# Red (#e03131) is never a tree colour: it stays reserved for review notes.
TREE_COLORS = ["#f08c00", "#2f9e44", "#1971c2", "#9c36b5", "#0c8599", "#e8590c"]
TREE_STYLES = ("frame", "outline", "outline+text")
FRAME_PAD = 45
TREE_LABEL_SIZE = 32  # big enough to read on the whole-canvas view


def _tree_skyline(rects: list[tuple[float, float, float, float]], pad: float,
                  avoid: list | None = None) -> list[tuple[float, float]]:
    """A dashed outline hugging a tree's boxes: the union of their padded rectangles, traced as a
    stepped polygon (top edge left->right, bottom edge right->left), so it never cuts through
    another tree's boxes the way one big bounding box would."""
    R = [(x - pad, y - pad, x + w + pad, y + h + pad) for x, y, w, h in rects]
    # Snap left / right edges that are within 60px of each other to the outermost one, so boxes of
    # slightly different widths in one column don't leave 14px slivers that break the outline up.
    def _snap(vals, outer):
        vals = sorted(set(vals))
        groups, cur = [], [vals[0]]
        for v in vals[1:]:
            if v - cur[-1] <= 60:
                cur.append(v)
            else:
                groups.append(cur); cur = [v]
        groups.append(cur)
        return {v: outer(g) for g in groups for v in g}
    sl, sr = _snap([r[0] for r in R], min), _snap([r[2] for r in R], max)
    R = [(sl[r[0]], r[1], sr[r[2]], r[3]) for r in R]
    xs = sorted({r[0] for r in R} | {r[2] for r in R})
    slabs = []
    for x0, x1 in zip(xs, xs[1:]):
        hit = [r for r in R if r[0] < x1 - 0.5 and r[2] > x0 + 0.5]
        if hit:
            slabs.append([x0, x1, min(r[1] for r in hit), max(r[3] for r in hit)])
    merged: list[list[float]] = []
    for s in slabs:
        if merged and abs(merged[-1][1] - s[0]) < 0.5 and merged[-1][2:] == s[2:]:
            merged[-1][1] = s[1]
        else:
            merged.append(s)
    if not merged:
        return []
    # Bridge horizontal gaps between columns with a corridor, so the outline steps around the gap
    # instead of jumping diagonally across it: the vertical overlap of the two neighbours, or (if
    # they don't overlap) the space between them.
    bridged = [merged[0]]
    for s in merged[1:]:
        p_ = bridged[-1]
        if s[0] - p_[1] > 0.5:
            top_, bot_ = max(p_[2], s[2]), min(p_[3], s[3])
            if bot_ - top_ < 2 * pad:
                if p_[3] < s[2]:
                    top_, bot_ = p_[3] - 2 * pad, s[2] + 2 * pad
                elif s[3] < p_[2]:
                    top_, bot_ = s[3] - 2 * pad, p_[2] + 2 * pad
            bridged.append([p_[1], s[0], top_, bot_])
        bridged.append(s)
    merged = bridged
    # Calm the outline (owner, 2026-11-24: "no need of so much detailing between adjacent boxes of
    # the same tree ... it should look good"): fill narrow notches and flatten small steps, as long
    # as the filled area never covers another tree's box. Repeat until nothing changes.
    A = [(x - pad / 2, y - pad / 2, x + w + pad / 2, y + h + pad / 2) for x, y, w, h in (avoid or [])]

    def free(x0, x1, y0, y1):
        lo, hi = min(y0, y1), max(y0, y1)
        return not any(a[0] < x1 and a[2] > x0 and a[1] < hi and a[3] > lo for a in A)

    NOTCH_W, STEP_H = 520.0, 90.0

    def _fill_runs(k, deeper):  # k=2 top edge (dip = larger y), k=3 bottom edge (dip = smaller y)
        n, did = len(merged), False
        for i in range(1, n - 1):
            edge = merged[i - 1][k]
            if not deeper(merged[i][k], edge):
                continue
            j = i
            while j + 1 < n and deeper(merged[j + 1][k], edge) and merged[j + 1][1] - merged[i][0] <= NOTCH_W:
                j += 1
            if j + 1 >= n or merged[j][1] - merged[i][0] > NOTCH_W:
                continue
            want = max(edge, merged[j + 1][k]) if k == 2 else min(edge, merged[j + 1][k])
            run = merged[i:j + 1]
            if all(deeper(s[k], want) for s in run) and all(
                    free(s[0], s[1], want, s[k]) for s in run):
                for s in run:
                    s[k] = want
                did = True
        return did

    for _ in range(20):
        a_ = _fill_runs(2, lambda v, e: v > e + 0.5)
        b_ = _fill_runs(3, lambda v, e: v < e - 0.5)
        if not (a_ or b_):
            break
    for _ in range(40):
        changed = False
        for i in range(len(merged)):
            s = merged[i]
            L = merged[i - 1] if i > 0 else None
            Rn = merged[i + 1] if i + 1 < len(merged) else None
            # top edge (smaller y = higher): a dip between two higher neighbours, or a small step
            cands = [n[2] for n in (L, Rn) if n is not None]
            if cands:
                if L and Rn and s[2] > L[2] and s[2] > Rn[2] and s[1] - s[0] <= NOTCH_W:
                    want = max(L[2], Rn[2])
                elif any(0 < s[2] - c <= STEP_H for c in cands):
                    want = min(c for c in cands if 0 < s[2] - c <= STEP_H)
                else:
                    want = s[2]
                if want < s[2] and free(s[0], s[1], want, s[2]):
                    s[2] = want
                    changed = True
            cands = [n[3] for n in (L, Rn) if n is not None]
            if cands:
                if L and Rn and s[3] < L[3] and s[3] < Rn[3] and s[1] - s[0] <= NOTCH_W:
                    want = min(L[3], Rn[3])
                elif any(0 < c - s[3] <= STEP_H for c in cands):
                    want = max(c for c in cands if 0 < c - s[3] <= STEP_H)
                else:
                    want = s[3]
                if want > s[3] and free(s[0], s[1], s[3], want):
                    s[3] = want
                    changed = True
        if not changed:
            break
    calm: list[list[float]] = []
    for s in merged:
        if calm and calm[-1][2:] == s[2:]:
            calm[-1][1] = s[1]
        else:
            calm.append(list(s))
    merged = calm
    top, bot = [], []
    for x0, x1, y0, y1 in merged:
        top += [(x0, y0), (x1, y0)]
    for x0, x1, y0, y1 in reversed(merged):
        bot += [(x1, y1), (x0, y1)]
    pts = top + bot
    pts.append(pts[0])
    return pts


def _place_tree_label(b: "Builder", i: int, label: str, col: str, pts) -> None:
    """Put a tree's label next to its outline where it touches NOTHING else — no box, no text,
    no arrow, no other outline (owner, 2026-11-24: the TREE 3 label sat on an arrow and its label).
    Candidates: above / below each horizontal edge of the outline, right end first."""
    lw, lh = text_w(label, TREE_LABEL_SIZE), TREE_LABEL_SIZE * LH
    rects, segs = [], []
    for el in b.elements:
        if el["type"] in ("arrow", "line"):
            P = [(el["x"] + q[0], el["y"] + q[1]) for q in el["points"]]
            segs += list(zip(P, P[1:]))
        else:
            rects.append((el["x"], el["y"], el["width"], el["height"]))
    own = list(zip(pts, pts[1:]))
    edges = sorted([s for s in own if abs(s[0][1] - s[1][1]) < 0.5],
                   key=lambda s: (min(s[0][1], s[1][1]), -max(s[0][0], s[1][0])))
    gap = 10
    cands = []
    for (a, c) in edges:
        xr, xl, y = max(a[0], c[0]), min(a[0], c[0]), a[1]
        if xr - xl < lw:
            continue
        # slide along the edge from its right end, above it first, then below it
        steps = [xr - lw - k * 40 for k in range(int((xr - xl - lw) // 40) + 1)]
        cands += [(sx_, y - lh - gap) for sx_ in steps] + [(sx_, y + gap) for sx_ in steps]

    def clash(x, y):
        box = (x - 8, y - 8, lw + 16, lh + 16)
        area = 0.0
        for r in rects:
            ox = min(r[0] + r[2], box[0] + box[2]) - max(r[0], box[0])
            oy = min(r[1] + r[3], box[1] + box[3]) - max(r[1], box[1])
            if ox > 0 and oy > 0:
                area += ox * oy
        area += sum(2000.0 for s in segs if _hits(s, box, pad=0))
        return area

    if not cands:
        cands = [(pts[0][0], pts[0][1] - lh - gap)]
    x, y = min(cands, key=lambda c: (clash(*c) > 0, clash(*c)))
    b.text(f"treelabel_{i}", x, y, [label], TREE_LABEL_SIZE, color=col)


def apply_tree_style(b: "Builder", spec: "Spec", data: dict, boxes: dict) -> list[str]:
    style = data.get("treeStyle", "frame")
    if style not in TREE_STYLES:
        return [f"unknown treeStyle {style!r} — use one of {TREE_STYLES}"]
    tree_of: dict[str, int] = {}
    trees = data["trees"]
    for i, tr in enumerate(trees):
        for nid in tr.get("nodes", []):
            tree_of[nid] = i

    def tree_for(nid):
        cur = nid
        while cur is not None:
            if cur in tree_of:
                return tree_of[cur]
            cur = spec.parent.get(cur)
        return None

    def color(i):
        return trees[i].get("color") or TREE_COLORS[i % len(TREE_COLORS)]

    for el in b.elements:
        own = b.owner_of.get(el["id"])
        if el.get("strokeColor") == RED or own is None:
            continue
        if isinstance(own, tuple):  # an arrow, or its label: the branch's colour wins over tree 1
            ti = [tree_for(own[1]), tree_for(own[2])]
            ti = [x for x in ti if x is not None]
            if not ti:
                continue
            i = max(ti)
        else:
            i = tree_for(own)
            if i is None:
                continue
        if style == "frame":
            continue
        if el["type"] in ("rectangle", "arrow", "line"):
            el["strokeColor"] = color(i)
        elif el["type"] == "text" and style == "outline+text":
            el["strokeColor"] = color(i)

    lines = []
    pending_labels = []  # labels go in after EVERY outline exists, so none can cross a later one
    for i, tr in enumerate(trees):
        top = [nid for nid in tr.get("nodes", []) if f"box_{nid}" in b.by_id]
        rects = [boxes[nid] for nid in top if nid in boxes]
        if not rects:
            continue
        label = tr.get("label") or f"TREE {i + 1}"
        if style == "frame":
            others = [boxes[k] for k in boxes if k not in set(top) and spec.parent.get(k) is None
                      and tree_for(k) is not None and tree_for(k) != i]
            pts = _tree_skyline(rects, FRAME_PAD, others)
            x0 = min(p[0] for p in pts); y0 = min(p[1] for p in pts)
            rel = [[round(px - x0, 2), round(py - y0, 2)] for px, py in pts]
            el = b._base(f"treeframe_{i}", "line", x0, y0, max(r[0] for r in rel), max(r[1] for r in rel))
            el.update({"strokeColor": color(i), "strokeStyle": "dashed", "strokeWidth": 2,
                       "points": rel, "lastCommittedPoint": None, "startBinding": None,
                       "endBinding": None, "startArrowhead": None, "endArrowhead": None,
                       "roundness": None})
            pending_labels.append((i, label, color(i), pts))
        else:
            x1 = max(r[0] + r[2] for r in rects); y0 = min(r[1] for r in rects)
            b.text(f"treelabel_{i}", x1 - text_w(label, TREE_LABEL_SIZE), y0 - TREE_LABEL_SIZE * LH - 14,
                   [label], TREE_LABEL_SIZE, color=color(i))
        lines.append(f"tree {i + 1} ({color(i)}, {style}): {label} — {len(top)} boxes")
    for args in pending_labels:
        _place_tree_label(b, *args)
    return lines


# ---------------------------------------------------------------- element factory
class Builder:
    def __init__(self) -> None:
        self.elements: list[dict] = []
        self.by_id: dict[str, dict] = {}
        # who drew each element: a node id, or ("edge", from, to) — used by the tree colours
        self.owner = None
        self.owner_of: dict[str, object] = {}

    def _base(self, eid: str, etype: str, x, y, w, h) -> dict:
        seed = int(hashlib.md5(eid.encode()).hexdigest()[:8], 16)
        el = {
            "id": eid, "type": etype,
            "x": round(x, 2), "y": round(y, 2), "width": round(w, 2), "height": round(h, 2),
            "angle": 0, "strokeColor": INK, "backgroundColor": "transparent",
            "fillStyle": "solid", "strokeWidth": 2, "strokeStyle": "solid",
            "roughness": 0, "opacity": 100, "groupIds": [], "frameId": None,
            "roundness": None, "seed": seed, "version": 1, "versionNonce": seed ^ 0x5F5F,
            "isDeleted": False, "boundElements": [], "updated": NOW, "link": None, "locked": False,
        }
        self.elements.append(el)
        self.by_id[eid] = el
        self.owner_of[eid] = self.owner
        return el

    def rect(self, eid, x, y, w, h, dashed=False, stroke_width=2) -> dict:
        el = self._base(eid, "rectangle", x, y, w, h)
        el["roundness"] = {"type": 3}
        el["strokeStyle"] = "dashed" if dashed else "solid"
        el["strokeWidth"] = stroke_width
        return el

    def text(self, eid, x, y, lines, size, align="left", color=INK, container=None, w=None) -> dict:
        s = "\n".join(lines)
        tw_ = w if w is not None else text_w(s, size)
        el = self._base(eid, "text", x, y, tw_, block_h(lines, size))
        el.update({
            "strokeColor": color, "strokeWidth": 1, "boundElements": None,
            "text": s, "originalText": s, "fontSize": size, "fontFamily": FONT,
            "textAlign": align, "verticalAlign": "middle" if container else "top",
            "containerId": container, "lineHeight": LH, "autoResize": True,
        })
        return el


# ---------------------------------------------------------------- spec walking
class Spec:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.sections: list[dict] = data.get("sections") or []
        self.top_nodes: list[dict] = data.get("nodes") or []
        if self.sections and self.top_nodes:
            sys.exit("spec: use either 'sections' or top-level 'nodes', not both")
        self.edges: list[dict] = data.get("edges") or []
        self.notes: dict[str, str] = {}
        for n in data.get("notes") or []:
            self.notes[n["for"]] = (self.notes.get(n["for"], "") + "\n" + n["text"]).strip()
        self.nodes: dict[str, dict] = {}
        self.parent: dict[str, str | None] = {}
        for s in self.sections:
            s["_section"] = True
            self._index(s, None, -1)
            for n in s.get("nodes") or []:
                self._index(n, s["id"], 0)
        for n in self.top_nodes:
            self._index(n, None, 0)
        for e in self.edges:
            for k in ("from", "to"):
                if e[k] not in self.nodes:
                    sys.exit(f"spec: edge {e} refers to unknown id '{e[k]}'")
            if e["to"] in self.ancestors(e["from"]) or e["from"] in self.ancestors(e["to"]):
                sys.exit(f"spec: edge {e['from']} -> {e['to']} connects a box to its own container; "
                         "nested boxes are connected by being inside, not by arrows")
            if e.get("style", "solid") not in ("solid", "dotted", "dashed"):
                sys.exit(f"spec: edge style must be solid|dotted|dashed, got {e.get('style')}")
            # Tree workflow: a dotted arrow means "only one of these two paths runs, and this is
            # the condition that picks it" — an unlabelled dotted arrow leaves the reader to
            # guess which case they are looking at, so the condition is required, not optional.
            if e.get("style") == "dotted" and not (e.get("condition") or "").strip():
                sys.exit(f"spec: dotted edge {e['from']} -> {e['to']} needs a \"condition\" "
                         "(what decides this branch, e.g. \"t < 30 s\"); a solid arrow is the one "
                         "to use when the output really goes to both boxes")
        for nid, n in self.nodes.items():
            side = n.get("side", "auto")
            if side not in ("above", "below", "auto"):
                sys.exit(f"spec: box '{nid}' has side '{side}' — use above, below or auto")
            if n.get("anchor") and n["anchor"] not in self.nodes:
                sys.exit(f"spec: box '{nid}' anchors to unknown box '{n['anchor']}'")
            if n.get("leaf") and (n.get("children") or n.get("story")):
                sys.exit(f"spec: leaf box '{nid}' is a small plain stop — it carries one line, "
                         "no children and no story strip")

    def _index(self, n: dict, parent: str | None, depth: int) -> None:
        if "id" not in n:
            sys.exit(f"spec: every box needs an 'id': {n}")
        if n["id"] in self.nodes:
            sys.exit(f"spec: duplicate id '{n['id']}'")
        n["_depth"] = depth
        self.nodes[n["id"]] = n
        self.parent[n["id"]] = parent
        for c in n.get("children") or []:
            self._index(c, n["id"], depth + 1)

    def kids(self, n: dict) -> list[dict]:
        return (n.get("nodes") if n.get("_section") else n.get("children")) or []

    def ancestors(self, nid: str) -> list[str]:
        out, p = [], self.parent.get(nid)
        while p:
            out.append(p)
            p = self.parent.get(p)
        return out


# ---------------------------------------------------------------- "the story" (worked example)
def _story_text(n: dict) -> str:
    """Normalise a node's `story` (string or list of lines) into one piece of text, the way
    `desc` already is, with the story name (default "Tejas:", spec-level `storyName`) prefixed to
    the first line — so the strip always reads "<name>: <what this example looks like here>",
    never a bare line of numbers with no owner."""
    story = n.get("story")
    if story is None:
        # Bug fix: without this, a box with no "story" field at all fell through to
        # `lines = [story]` -> `[None]` -> `str(None)` = the literal text "None" (truthy,
        # non-empty) -> every box in the diagram grew a "Tejas: None" strip, not just the
        # ones that actually opted in.
        return ""
    lines = story if isinstance(story, list) else [story]
    lines = [str(l) for l in lines if str(l).strip()]
    if not lines:
        return ""
    # Bug fix (small1 review, wording fault: "Tejas: Tejas says ... is doubled"): a spec author
    # naturally writes the example in first person ("Tejas says ...", "Tejas: ..."), since that's
    # how the owner tells it out loud — this used to always prepend STORY_NAME regardless, so a
    # story already naming the person got it twice. Only add the prefix when the line doesn't
    # already open with the bare name (with or without its own colon/punctuation).
    bare_name = STORY_NAME.rstrip(":").strip().lower()
    first_word = re.split(r"[\s:,]", lines[0], maxsplit=1)[0].lower()
    if first_word != bare_name:
        lines[0] = f"{STORY_NAME} {lines[0]}"
    return "\n".join(lines)


# ---------------------------------------------------------------- measuring
def measure(spec: Spec, n: dict) -> None:
    section = n.get("_section", False)
    if section:
        tsize, pad = SIZE_SECTION, SECTION_PAD
    elif n.get("leaf"):
        # A leaf is a deliberate full stop (hardware, a user action, a remote server, "continue
        # here") — it reads as smaller and quieter than a real step, so no arrow dangles.
        tsize, pad = SIZE_CHILD_TITLE, LEAF_PAD
    else:
        tsize, pad = (SIZE_TITLE if n["_depth"] == 0 else SIZE_CHILD_TITLE), PAD
    wrapw = n.get("wrap", WRAP)

    def _measure_story(w):
        # Plain text, not a bordered strip (see STORY_INSET's own comment above) — sized
        # exactly like a description block, just with STORY_INSET (== PAD) for margins
        # instead of a box's own 2*pad, since there's no border eating into the width.
        text = _story_text(n)
        if not text:
            return [], 0.0, 0.0
        lines = wrap(text, SIZE_STORY, max(w - 2 * STORY_INSET, 80))
        story_w = text_w("\n".join(lines), SIZE_STORY) + 2 * STORY_INSET
        story_h = block_h(lines, SIZE_STORY)
        return lines, story_w, story_h

    # Review note (ASSUMPTION/etc, if any) used to float as free-floating red text *above* the
    # box, in a separate "slot" the box's own column reserved on top of it — which the review
    # named as fault #8: "floating red assumption notes with no anchor", because its position
    # relative to the box depended on column alignment (see layout_group's top-align comment),
    # not on anything about the box itself. SKILL.md's own rule says "attach to the flow's
    # first/last box", and the Annotations rule wants it fixed in place, not drifting — so it's
    # now part of the box's own header block (title -> note -> description), exactly like a
    # second description paragraph that happens to be red, sharing every box/arrow collision
    # check the title and description already get for free.
    note = spec.notes.get(n["id"])
    n["_note_lines"] = wrap(note, SIZE_BODY, wrapw) if note else []

    n["_title_lines"] = wrap(n.get("title", ""), tsize, max(wrapw, 360 if section else wrapw))
    n["_desc_lines"] = wrap(n.get("desc", ""), SIZE_BODY, wrapw) if n.get("desc") else []
    n["_story_lines"], story_w, n["_story_h"] = _measure_story(wrapw)
    n["_tsize"], n["_pad"] = tsize, pad

    def _head_dims():
        head_w = max(text_w("\n".join(n["_title_lines"]), tsize), text_w("\n".join(n["_desc_lines"]), SIZE_BODY),
                      text_w("\n".join(n["_note_lines"]), SIZE_BODY), story_w)
        head_h = block_h(n["_title_lines"], tsize)
        if n["_note_lines"]:
            head_h += HEAD_GAP + block_h(n["_note_lines"], SIZE_BODY)
        if n["_desc_lines"]:
            head_h += HEAD_GAP + block_h(n["_desc_lines"], SIZE_BODY)
        return head_w, head_h

    head_w, head_h = _head_dims()
    # Bug fix (2026-11-24, owner review): a story or code-ish line (anything with "->", "=", ...)
    # may run to CODE_MAX (560px) while the description and title were already wrapped at the
    # narrow `wrapw` (300px). The box then grew to the long line's width, but the description
    # stayed a squeezed 300px column in its left half, and titles broke early ("Understand and
    # check the / answer"). Once the box's real width is known, re-wrap title, note and
    # description to fill it — the same fix boxes with children already get further down.
    if "wrap" not in n and not section and head_w > wrapw + 1:
        n["_title_lines"] = wrap(n.get("title", ""), tsize, head_w)
        if note:
            n["_note_lines"] = wrap(note, SIZE_BODY, head_w)
        if n.get("desc"):
            n["_desc_lines"] = wrap(n["desc"], SIZE_BODY, head_w)
        # the example ("story") line too — it used to keep the narrow first wrap and break early
        n["_story_lines"], story_w, n["_story_h"] = _measure_story(head_w + 2 * STORY_INSET)
        head_w, head_h = _head_dims()
    n["_head_h"] = head_h

    kids = spec.kids(n)
    if kids:
        for k in kids:
            measure(spec, k)
        mode = n.get("layout") or ("flow" if section else "auto")
        # Bug fix (small2 review, faults #8/#10: "Voice detector" box with 3 children wide
        # enough to need its own crop; "Stop watches" box ~3x wider than its row siblings): a
        # nested (non-section) box's children never wrapped into more than one row no matter how
        # wide the row-of-children got — only a section's own `nodes` ever passed `wrap=True` to
        # layout_group. Three same-rank children with no edges between them (the "row" default
        # under Arrows/layout) packed into one wide band regardless of the parent's own width
        # budget, ballooning the parent far past its siblings (SKILL.md's own "keep sibling box
        # sizes within ~2x" rule, with nothing enforcing it for nested fan-outs). Wrapping nested
        # children toward the same target aspect sections already use fixes the width without
        # dropping any content — wrap_bands only ever kicks in past 2 columns anyway, so an
        # ordinary 2-child nest (pre-roll/hard-cap, etc.) is untouched.
        pos, gw, gh = layout_group(spec, kids, mode, nested=not section, wrap=True,
                                    band_key=f"section:{n['id']}" if section else f"node:{n['id']}")
        n["_group"] = (pos, gw, gh)
        if "wrap" not in n and gw > wrapw:  # use the parent's own full width instead of the guess above
            # Bug fix: this used to only re-wrap the *description* to the container's real width —
            # the title kept the narrow 360px-floor guess from above even once the box ended up
            # much wider than that once its children were measured. For a section with no `desc`
            # at all (the normal case — sections are just a title over their nodes), the title
            # NEVER got re-wrapped, so a title a little over 360px wrapped onto 3 lines even inside
            # a 7,000px-wide section (run10 review #8: the section title wrapping to 3 lines).
            if n.get("title"):
                n["_title_lines"] = wrap(n["title"], tsize, max(gw, 360 if section else gw))
            if note:
                n["_note_lines"] = wrap(note, SIZE_BODY, gw)
            if n.get("desc"):
                n["_desc_lines"] = wrap(n["desc"], SIZE_BODY, gw)
            n["_story_lines"], story_w, n["_story_h"] = _measure_story(gw)
            head_w, head_h = _head_dims()
            n["_head_h"] = head_h
        gap = SECTION_TITLE_GAP if section else CHILD_GAP
        w = max(head_w, gw) + 2 * pad
        h = pad + head_h + gap + gh + pad
    else:
        w = head_w + 2 * pad
        h = pad + head_h + pad
    if n["_story_lines"]:
        h += STORY_GAP + n["_story_h"]
    n["_w"] = max(w, LEAF_MIN_W if n.get("leaf") else MIN_W, n.get("width", 0))
    n["_h"] = max(h, n.get("height", 0))
    # The box's own note is drawn inside the box (see the note comment above), so the only thing
    # that still needs room reserved outside it is an open end's red marker: a short arrow plus
    # one or two lines of red text, above the box for an unresolved input, below it for an
    # unresolved output. The slot is the box plus those strips; `_box_dx/_box_dy` say where the
    # box itself sits inside the slot (place() adds them, every caller passes slot coordinates).
    n["_open_in_lines"] = _open_lines(n, "in")
    n["_open_out_lines"] = _open_lines(n, "out")
    slot_from_marks(n)


def slot_from_marks(n: dict) -> None:
    """(Re)compute a box's slot from the box itself plus whatever open-end markers it carries.
    `_open_in_side` is "above" (the normal look: a short red arrow dropping into the box) or
    "below" — layout_group switches an input marker to "below" when a reverse tree already
    occupies the space above the box, so the marker and the tree never fight for the same
    strip. The `*_base` values are the starting point layout_group grows for a tower, so
    re-running it never compounds its own last answer."""
    in_lines, out_lines = n["_open_in_lines"], n["_open_out_lines"]
    in_w = text_w("\n".join(in_lines), SIZE_BODY) if in_lines else 0.0
    out_w = text_w("\n".join(out_lines), SIZE_BODY) if out_lines else 0.0

    def strip_h(lines):
        return block_h(lines, SIZE_BODY) + OPEN_MARK_GAP + OPEN_MARK_ARROW if lines else 0.0

    in_below = n.get("_open_in_side") == "below"
    n["_open_in_h"] = strip_h(in_lines) if not in_below else 0.0
    n["_open_in_below_h"] = strip_h(in_lines) if in_below else 0.0
    n["_open_out_h"] = strip_h(out_lines)
    n["_below_h"] = n["_open_out_h"] + n["_open_in_below_h"]
    n["_slot_w_base"] = max(n["_w"], in_w, out_w)
    n["_slot_h_base"] = n["_open_in_h"] + n["_h"] + n["_below_h"]
    n["_box_dx_base"] = (n["_slot_w_base"] - n["_w"]) / 2
    n["_box_dy_base"] = n["_open_in_h"]
    n["_slot_w"], n["_slot_h"] = n["_slot_w_base"], n["_slot_h_base"]
    n["_box_dx"], n["_box_dy"] = n["_box_dx_base"], n["_box_dy_base"]


def _open_lines(n: dict, kind: str) -> list[str]:
    """The red "from ? (not traced yet)" marker's own text for one box (SKILL.md, the tree
    workflow): the standing marker line, then whatever the open end's own note says about what
    is missing and where to look for it. An unresolved end is always *visible* — never a silent
    gap in the picture and never a dangling arrow."""
    raw = n.get("openIn" if kind == "in" else "openOut")
    if not raw:
        return []
    notes = raw if isinstance(raw, list) else [raw]
    notes = [str(t).strip() for t in notes if str(t).strip()]
    head = OPEN_MARK_TEXT if kind == "in" else OPEN_MARK_TEXT_OUT
    lines: list[str] = []
    for t in notes:
        lines += wrap(f"{head} {t}" if t else head, SIZE_BODY, 320)
    return lines or wrap(head, SIZE_BODY, 320)


def wrap_bands(sizes: list[tuple[float, float]], target_aspect: float, gap: float,
               edges: list[tuple[int, int]] | None = None) -> list[list[int]]:
    """Group ordered items (e.g. columns, or sections) into rows ("bands") so the
    overall block approaches target_aspect, the way text wraps: left-to-right
    order is never changed, and the split is found by one deterministic dynamic
    program (not a search/trial-and-error loop — it never re-lays-out the
    diagram, it only scores the n-1 possible cut points once up front).

    `edges` are (i, j) index pairs (i < j) of same-group connections that would
    become a cross-row connector if a cut landed between them. The DP charges a
    cost for every edge a candidate cut would split, alongside a cost for how far
    each band's width is from the even-split target — so it avoids landing a cut
    in the middle of a hub's incoming/outgoing edges, which used to turn short
    "feeds forward" arrows into long diagonal connectors that clipped through
    whatever sat between the two bands (see run1 LIMITATIONS #1).

    A band's own height is set by its tallest item, and every *other* item in
    that band is top-aligned (see layout_group) — so a band mixing one very tall
    item with several short ones leaves real empty canvas under each short one,
    up to the tall item's own height. The old cost only balanced band *width*,
    so it happily grouped a short, stand-alone box into the same band as a box
    three times its height (small1 review, visual faults #3/#4: "large empty
    band", "large empty void" — a 9-box straight chain where one box per column
    put a short box and a tall nested-children box in the same row). Charge a
    cost for that wasted area too, so the DP prefers a cut that separates a
    short run of items from a much taller neighbour over one that merely
    balances width.
    Returns a list of bands, each a list of indices into `sizes`."""
    n = len(sizes)
    if n < 2:
        return [list(range(n))]
    widths = [w for w, _ in sizes]
    heights = [h for _, h in sizes]
    total_w = sum(widths) + gap * (n - 1)
    max_h = max(heights) or 1.0
    nat_aspect = total_w / max_h
    if nat_aspect <= target_aspect * 1.15:
        return [list(range(n))]  # already close enough to the target shape as one row

    nbands = max(2, round(math.sqrt(nat_aspect / target_aspect)))
    band_budget = total_w / nbands

    # cut_cost[p] = how many same-group edges span the cut point "between item
    # p-1 and item p" (p in 1..n-1). Computed once; independent of which other
    # cuts end up chosen, which is what makes the DP below exact and still O(n^2).
    cut_cost = [0] * n
    for i, j in (edges or []):
        for p in range(i + 1, min(j, n - 1) + 1):
            cut_cost[p] += 1

    prefix = [0.0]
    for w in widths:
        prefix.append(prefix[-1] + w)
    prefix_area = [0.0]
    for w, h in zip(widths, heights):
        prefix_area.append(prefix_area[-1] + w * h)

    def band_width(a: int, c: int) -> float:
        return (prefix[c] - prefix[a]) + gap * (c - a - 1)

    def band_empty_ratio(a: int, c: int) -> float:
        """Fraction of (band_width x tallest-item-height) that no item actually
        occupies — the same "mostly empty" measure build_report's own
        EMPTY_WARN_RATIO uses after the fact, computed here up front so the DP
        can steer away from it instead of only ever reporting it."""
        bh = max(heights[a:c])
        area = band_width(a, c) * bh
        if area <= 0:
            return 0.0
        occupied = prefix_area[c] - prefix_area[a]
        return max(0.0, 1.0 - occupied / area)

    EDGE_WEIGHT = 0.2  # one crossing edge costs about as much as a ~45%-of-budget
                        # width imbalance — present, but not so heavy that a single
                        # hub edge forces absurdly uneven bands
    EMPTY_WEIGHT = 0.9  # a band left ~100% empty under its short items (ratio=1)
                        # costs roughly four times a worst-case width imbalance
                        # (dev≈1 -> dev²=1) — heavier than EDGE_WEIGHT because an
                        # empty void is a clean_look fault a reader sees instantly,
                        # where one crossed edge is often still readable.
    dp = [math.inf] * (n + 1)
    choice = [-1] * (n + 1)
    dp[0] = 0.0
    for k in range(1, n + 1):
        for j in range(k):
            dev = (band_width(j, k) - band_budget) / band_budget
            empty = band_empty_ratio(j, k)
            cost = dp[j] + dev * dev + EDGE_WEIGHT * cut_cost[j] + EMPTY_WEIGHT * empty * empty
            if cost < dp[k]:
                dp[k], choice[k] = cost, j
    bounds = []
    k = n
    while k > 0:
        j = choice[k]
        bounds.append((j, k))
        k = j
    bounds.reverse()
    return [list(range(a, c)) for a, c in bounds]


def _band_label(band_key: str | None) -> str:
    """A wrapped-row warning used to just say "row 2/2" with no hint of *which*
    wrapped group — with more than one wrapped section in a diagram, that meant
    reading build_flow.py's own internals to find out which (see run5
    LIMITATIONS #3). Name the container instead."""
    if not band_key or band_key == "top":
        return "the diagram's"
    if band_key == "sections":
        return "the sections row's"
    if band_key.startswith("section:"):
        return f"{band_key.split(':', 1)[1]} section's own"
    return f"{band_key}'s own"


def edge_label(e: dict) -> str:
    """What is written on an arrow: what flows along it (`label`), and — for a dotted arrow,
    where only one of two paths runs — the `condition` that picks it ("t < 30 s"). Both appear
    on the arrow; a reader should never have to guess which case they are following."""
    parts = [str(e.get("label") or "").strip(), str(e.get("condition") or "").strip()]
    return "\n".join(p for p in parts if p)


# ---------------------------------------------------------------- satellites (reverse trees)
BALANCED: list[tuple[str, str, str]] = []   # (hub, satellite, side it was moved to) — reported
WIDE_SAT_SLOTS: list[tuple[str, float, float]] = []  # (box, slot width, own width) — warned
CENTERED_FANINS: list[tuple[str, str]] = []  # (middle box of the input column, hub) — reported
FANIN_PAIRS: set[tuple[str, str]] = set()    # (source, hub) for every box of a centred fan-in column
def _resolve_satellites(spec: Spec, items: list[dict]) -> dict[str, tuple[str, str]]:
    """Which boxes in this group are satellites, and what each one hangs off:
    `{satellite id: (anchor id, "above"|"below")}`.

    A box asks to be a satellite with `"side": "above"` (a producer traced backwards, drawn over
    the box it feeds) or `"below"`. Its anchor is its explicit `"anchor"` if it has one,
    otherwise the box it feeds (its first outgoing arrow), otherwise the box that feeds it — so
    a reverse tree built one box at a time never needs the author to say anything but "above".
    A satellite whose anchor chain loops back on itself stays on the spine instead (no tower can
    be built from a cycle); everything here is one deterministic pass, no search."""
    idset = {n["id"] for n in items}

    def lift(x):
        while x is not None and x not in idset:
            x = spec.parent.get(x)
        return x

    want = {n["id"]: n["side"] for n in items if n.get("side") in ("above", "below")}
    if not want:
        return {}
    anchor_of: dict[str, str | None] = {}
    for n in items:
        nid = n["id"]
        if nid not in want:
            continue
        if n.get("anchor"):
            a = lift(n["anchor"])
            anchor_of[nid] = a if a and a != nid else None
            continue
        outs = [lift(e["to"]) for e in spec.edges if lift(e["from"]) == nid]
        ins = [lift(e["from"]) for e in spec.edges if lift(e["to"]) == nid]
        picks = [c for c in outs + ins if c and c != nid]
        anchor_of[nid] = picks[0] if picks else None

    resolved: dict[str, tuple[str, str]] = {}
    for nid in [n["id"] for n in items if n["id"] in want]:  # items order: deterministic
        seen, cur, ok = {nid}, anchor_of[nid], anchor_of[nid] is not None
        while ok and cur in anchor_of:
            if cur in seen:
                ok = False
                break
            seen.add(cur)
            cur = anchor_of[cur]
            ok = cur is not None
        if ok:
            resolved[nid] = (anchor_of[nid], want[nid])
    # Balance a hub (owner's hand reorganisation, 2026-11-24): three or more producers stacked
    # in one row above a box made that row wider than the box and pushed every later column far
    # to the right. The owner moved one of three below the hub instead (arrow going up). So when
    # a box has 3+ direct satellites on one side and none on the other, every second one
    # (by spec order) moves to the other side. Only plain satellites move — one that has its own
    # tower stays put, so a chain is never split. A spec opts out with "balance": false on the hub.
    no_balance = {n["id"] for n in items if n.get("balance") is False}
    has_own = {a for a, _ in resolved.values()}
    by_anchor: dict[str, list[str]] = {}
    for nid, (a, s) in resolved.items():
        by_anchor.setdefault(a, []).append(nid)
    for a, sats in by_anchor.items():
        if a in no_balance:
            continue
        sides = {resolved[s][1] for s in sats}
        movable = [s for s in sats if s not in has_own]
        if len(sides) == 1 and len(movable) >= 3:
            other = "below" if "above" in sides else "above"
            for i, s in enumerate(movable):
                if i % 2 == 1:
                    resolved[s] = (a, other)
                    BALANCED.append((a, s, other))
    return resolved


def _sat_block(node: dict, side: str, sat_kids: dict) -> tuple[float, float, list]:
    """Size of the whole tower of satellites on one side of `node`, and the entries needed to
    place it: `(width, height, [(kid, kid_slot_width, kid_total_height, kid_own_block), ...])`.
    Each level is a row of boxes side by side; every box in a level is bottom-aligned (for
    "above") onto the same line, so several producers merge straight down into one consumer."""
    kids = (sat_kids.get(node["id"]) or {}).get(side) or []
    if not kids:
        return 0.0, 0.0, []
    entries, total_w, max_h = [], 0.0, 0.0
    for k in kids:
        kw, kh, kk = _sat_block(k, side, sat_kids)
        tw = max(k["_slot_w_base"], kw)
        th = k["_slot_h_base"] + (kh + SAT_GAP if kh else 0)
        entries.append((k, tw, th, (kw, kh, kk)))
        total_w += tw
        max_h = max(max_h, th)
    total_w += SAT_COL_GAP * (len(entries) - 1)
    return total_w, max_h, entries


def _sat_edge_y(n: dict, box_y: float, side: str) -> float:
    """The line a tower hangs off: the outer edge of whatever the box has already reserved on
    that side (its own open-end marker strip), never the box's own border — otherwise a tower
    would be drawn straight over the red marker underneath it."""
    return (box_y - n.get("_open_in_h", 0.0)) if side == "above" \
        else (box_y + n["_h"] + n.get("_below_h", 0.0))


def _emit_sat(pos: dict, node: dict, side: str, block: tuple, box_x: float, edge_y: float,
              placed: list[str]) -> None:
    """Write group-relative slot positions for one tower, given where its anchor's own box
    landed. Centres each level over the box it feeds, so the arrows coming down are short and
    straight rather than long diagonals from somewhere off to the side."""
    w, _h, entries = block
    if not entries:
        return
    x = box_x + node["_w"] / 2 - w / 2
    for k, tw, _th, kblock in entries:
        slot_x = x + (tw - k["_slot_w_base"]) / 2
        kbox_y = (edge_y - SAT_GAP - k["_h"]) if side == "above" else (edge_y + SAT_GAP)
        pos[k["id"]] = (slot_x, kbox_y - k["_box_dy_base"])
        placed.append(k["id"])
        _emit_sat(pos, k, side, kblock, slot_x + k["_box_dx"], _sat_edge_y(k, kbox_y, side), placed)
        x += tw + SAT_COL_GAP


def layout_group(spec: Spec, items: list[dict], mode: str, nested: bool, wrap: bool = False,
                  band_key: str | None = None):
    """Lay out sibling boxes left-to-right in layered columns. Returns (positions, w, h).
    If `wrap` is set and the natural single-row layout would be too long and thin,
    wraps the columns into stacked rows toward TARGET_ASPECT (see wrap_bands)."""
    # Satellites (a reverse tree drawn above the box it feeds) leave the column ranking
    # altogether — they are placed relative to their anchor afterwards, and the anchor's own
    # slot is grown to hold the whole tower so no neighbour can ever land underneath it.
    sat_of = _resolve_satellites(spec, items)
    sat_kids: dict[str, dict[str, list[dict]]] = {}
    for n in items:
        a = sat_of.get(n["id"])
        if a:
            sat_kids.setdefault(a[0], {}).setdefault(a[1], []).append(n)
    all_items = items
    items = [n for n in all_items if n["id"] not in sat_of]
    for n in items:
        above = _sat_block(n, "above", sat_kids)
        below = _sat_block(n, "below", sat_kids)
        if above[2] and n["_open_in_lines"] and n.get("_open_in_side") != "below":
            # A box can have one input traced (the tree above it) and another still open. Move
            # the red marker under the box so the tree's own arrows keep the straight way down
            # the middle, and the main path's arrow keeps the straight way in from the left.
            n["_open_in_side"] = "below"
            slot_from_marks(n)
        ext_top = (above[1] + SAT_GAP) if above[2] else 0.0
        ext_bot = (below[1] + SAT_GAP) if below[2] else 0.0
        n["_slot_w"] = max(n["_slot_w_base"], above[0], below[0])
        n["_slot_h"] = n["_slot_h_base"] + ext_top + ext_bot
        if n["_slot_w"] > 1.6 * n["_w"] and (above[2] or below[2]):
            WIDE_SAT_SLOTS.append((n["id"], n["_slot_w"], n["_w"]))
        n["_box_dx"] = n["_box_dx_base"] + (n["_slot_w"] - n["_slot_w_base"]) / 2
        n["_box_dy"] = n["_box_dy_base"] + ext_top
        n["_sat_blocks"] = (above, below)

    ids = [n["id"] for n in items]
    idset = set(ids)
    order = {nid: i for i, nid in enumerate(ids)}

    def lift(x):
        while x is not None and x not in idset:
            x = spec.parent.get(x)
        return x

    gedges = []
    for e in spec.edges:
        a, b = lift(e["from"]), lift(e["to"])
        if a and b and a != b:
            gedges.append((a, b, e))

    rank: dict[str, int] = {}
    back: set[tuple[str, str]] = set()
    if mode == "column":
        rank = {i: 0 for i in ids}
    elif mode == "row" or (mode == "auto" and nested and not gedges):
        rank = {i: k for k, i in enumerate(ids)}
    else:
        # drop back edges (DFS in spec order), then longest-path ranking
        succ = {i: [] for i in ids}
        for a, b, _ in gedges:
            succ[a].append(b)
        state: dict[str, int] = {}

        def dfs(u):
            state[u] = 1
            for v in succ[u]:
                if state.get(v) == 1:
                    back.add((u, v))
                elif v not in state:
                    dfs(v)
            state[u] = 2

        for i in ids:
            if i not in state:
                dfs(i)
        fwd = [(a, b) for a, b, _ in gedges if (a, b) not in back]
        rank = {i: 0 for i in ids}
        for _ in range(len(ids)):
            changed = False
            for a, b in fwd:
                if rank[b] < rank[a] + 1:
                    rank[b] = rank[a] + 1
                    changed = True
            if not changed:
                break
    for n in items:
        if "rank" in n:
            rank[n["id"]] = int(n["rank"])
    # Bug fix (small2 review, fault #6/#8/#10 — orphan stub arrows, crowding, empty bands): an
    # explicit "rank" override used to apply *after* the longest-path pass above and then stop —
    # every successor of the overridden node kept the rank it got from the node's own *pre*-
    # override position, so pushing one node later could silently land it in the exact same
    # column as its own successor (confirmed: small2's `vad` override to rank 3 left `isSpeech`,
    # ranked from `vad`'s natural rank 2, also at rank 3 — the LIMITATIONS.md-documented "rank
    # can silently reshuffle other nodes" warning, but worse than reshuffling: a same-rank
    # collision between a node and its own downstream child). Re-run the same forward relaxation
    # once more after overrides are applied so every successor is pushed to at least
    # rank[predecessor]+1 — never pulled backward, only carried forward, same rule as the
    # original pass, just given the final (overridden) starting ranks instead of the provisional
    # ones.
    if any("rank" in n for n in items) and "fwd" in locals():
        for _ in range(len(ids)):
            changed = False
            for a, b in fwd:
                if rank[b] < rank[a] + 1:
                    rank[b] = rank[a] + 1
                    changed = True
            if not changed:
                break

    ncols = max(rank.values()) + 1 if rank else 0
    cols: list[list[dict]] = [[] for _ in range(ncols)]
    for n in items:
        cols[rank[n["id"]]].append(n)
    # barycenter ordering (one left-to-right sweep), respecting explicit 'row'
    slot: dict[str, float] = {}
    for c, col in enumerate(cols):
        def key(n):
            if "row" in n:
                return (float(n["row"]), order[n["id"]])
            preds = [slot[a] for a, b, _ in gedges if b == n["id"] and a in slot and rank[a] < c]
            return (sum(preds) / len(preds) if preds else float(order[n["id"]]), order[n["id"]])
        col.sort(key=key)
        for k, n in enumerate(col):
            slot[n["id"]] = k

    # gaps between columns sized for labels sitting in them
    gaps = []
    for c in range(max(ncols - 1, 0)):
        crossing = [e for a, b, e in gedges if min(rank[a], rank[b]) <= c < max(rank[a], rank[b])]
        lw = [text_w(edge_label(e), SIZE_LABEL) for e in crossing if edge_label(e)]
        if nested:  # sub-parts sit close together inside their parent
            base = 90 if crossing else 36
        else:
            base = COL_GAP_MIN
        gaps.append(max(base, (max(lw) + 140) if lw else 0))
    row_gap = NESTED_ROW_GAP if nested else ROW_GAP
    vlabels = [text_w(edge_label(e), SIZE_LABEL) for a, b, e in gedges if edge_label(e) and rank[a] == rank[b]]
    if vlabels:
        row_gap = max(row_gap, SIZE_LABEL * LH + 50)

    col_w = [max(n["_slot_w"] for n in col) if col else 0 for col in cols]
    col_h = [sum(n["_slot_h"] for n in col) + row_gap * max(len(col) - 1, 0) for col in cols]

    bands = [list(range(ncols))]
    # A short main line (Rule 0: 5-7 boxes) is never wrapped into rows: wrapping it snaked the
    # spine and tangled every tower and hub (2026-11-24, the Phase 3 diagram flipped between one
    # row and a snake whenever a box got a little narrower). Only a long chain wraps.
    if wrap and mode not in ("row", "column") and ncols > (SPINE_NO_WRAP if not nested else 2):
        avg_gap = (sum(gaps) / len(gaps)) if gaps else COL_GAP_MIN
        col_edges = [(min(rank[a], rank[b]), max(rank[a], rank[b]))
                     for a, b, _ in gedges if rank[a] != rank[b]]
        bands = wrap_bands(list(zip(col_w, col_h)), TARGET_ASPECT, avg_gap, edges=col_edges)

    pos: dict[str, tuple[float, float]] = {}
    band_y = 0.0
    band_widths = []
    band_item_ids: list[list[str]] = []
    for bi, band in enumerate(bands):
        # Snake (boustrophedon) the rows: every other band reads right-to-left instead of
        # restarting at x=0 in the same direction as the row above it. A plain text-wrap-style
        # restart put the *last* column of row N directly above the *first* column of row N+1 —
        # the two ends of the chain crossing that row gutter — so the one edge connecting them
        # was a long diagonal nearly spanning the canvas, forced into a connector-stub pair
        # (small1 review, visual fault #1/#2: a dangling stub under "Cut Into 512-Reading
        # Windows" with its matching "from ..." label stranded far away above "Voice Detector").
        # Reversing alternate rows puts that same edge's two boxes directly adjacent (last of
        # row N sits right above first of row N+1), so route() finds a short, direct path there
        # instead — this is strictly geometry, not a search: band order is still exactly the
        # left-to-right rank order, just read backwards on alternate rows, the way a reader's
        # eye would naturally sweep back across a wrapped line.
        # Only snake a real chain. Parts with no arrows between them (a box's nested children
        # wrapping into a grid) have no edge to keep short, so reversing the second row just
        # scrambled their reading order: "1, 2 / 4, 3" (2026-11-24 owner review).
        if bi % 2 == 1 and gedges:
            band = list(reversed(band))
        # Every column starts its first *box* on the same line, not its first *slot*: a column
        # whose first box carries a reverse tree above it (or an open end's red marker) has a
        # tall empty strip on top of it, and top-aligning the slots would push that box far
        # below its neighbours — breaking the one thing the main path has to do, which is read
        # as a straight line left to right with the trees hanging over it.
        leads = {c: (cols[c][0].get("_box_dy", 0.0) if cols[c] else 0.0) for c in band}
        max_lead = max(leads.values()) if leads else 0.0
        band_col_h = [col_h[c] + (max_lead - leads[c]) for c in band]
        # Main line on ONE centre line (owner's drawings): boxes alone in their column (the spine)
        # are centred on the tallest of them instead of top-aligned, so every main-line arrow and
        # the middle arrow of a fan-in / fan-out runs dead straight. Only top-level chains.
        spine_h = max((cols[c][0]["_h"] for c in band if len(cols[c]) == 1), default=0.0) if not nested else 0.0
        if spine_h:
            band_col_h = [h_ + ((spine_h - cols[c][0]["_h"]) / 2 if len(cols[c]) == 1 else 0)
                          for h_, c in zip(band_col_h, band)]
        max_bh = max(band_col_h) if band_col_h else 0
        x = 0.0
        band_ids: list[str] = []
        for ci, c in enumerate(band):
            col = cols[c]
            # Top-align each column to band_y rather than centering it in the band's
            # tallest column: a short column (e.g. "mic", "queue") next to a tall one
            # (a box with several nested children) used to split its slack half above,
            # half below, scattering empty space across the row. Starting every column
            # at the same top edge collects that slack into one strip below — reads as
            # a shared baseline (closer to the owner's hand-drawn rows) instead of a
            # band of boxes floating at different heights with gaps on both sides.
            y = band_y + (max_lead - leads[c])
            # Fan-in column (owner's hand reorganisation, 2026-11-24): 3+ boxes in one column that
            # all feed the SAME box in the next column read best with their MIDDLE box level with
            # the main line, one half above it and one half below — the hub then gets short, even
            # arrows from both sides. Top-aligned, the column hung entirely below the line and the
            # hub's inputs came in long and lopsided. Only plain boxes (no towers of their own).
            if len(col) >= 3 and ci + 1 < len(band) and not any(k.get("_sat_blocks") and
                    (k["_sat_blocks"][0][2] or k["_sat_blocks"][1][2]) for k in col):
                nxt_ids = {k["id"] for k in cols[band[ci + 1]]}
                targets = set()
                for k in col:
                    outs = {lift(e["to"]) for e in spec.edges if lift(e["from"]) == k["id"]}
                    targets |= (outs & nxt_ids) if outs & nxt_ids else {None}
                if len(targets) == 1 and None not in targets:
                    mid = len(col) // 2
                    above_mid = sum(k["_slot_h"] for k in col[:mid]) + row_gap * mid
                    # y already puts the column's first box on the main line; lift it by exactly
                    # the height of the boxes above the middle one.
                    hub_id = next(iter(targets))
                    hub = next(k for k in cols[band[ci + 1]] if k["id"] == hub_id)
                    # Level the middle box's CENTRE with the hub's centre (owner's drawing: the
                    # middle arrow runs dead straight into the hub's cardinal point), not its top.
                    hub_h = spine_h if (spine_h and len(cols[band[ci + 1]]) == 1) else hub["_h"]
                    lift_by = (above_mid + col[mid].get("_box_dy", 0.0) - col[0].get("_box_dy", 0.0)
                               - (hub_h - col[mid]["_h"]) / 2)
                    for k in col:
                        FANIN_PAIRS.add((k["id"], hub_id))
                    if lift_by > 0:
                        y -= lift_by
                        CENTERED_FANINS.append((col[mid]["id"], hub_id))
            if spine_h and len(col) == 1:
                y += (spine_h - col[0]["_h"]) / 2
            for n in col:
                px = x + (col_w[c] - n["_slot_w"]) / 2
                pos[n["id"]] = (px, y)
                band_ids.append(n["id"])
                above, below = n.get("_sat_blocks") or ((0.0, 0.0, []), (0.0, 0.0, []))
                sat_ids: list[str] = []
                box_x, box_y = px + n["_box_dx"], y + n["_box_dy"]
                _emit_sat(pos, n, "above", above, box_x, _sat_edge_y(n, box_y, "above"), sat_ids)
                _emit_sat(pos, n, "below", below, box_x, _sat_edge_y(n, box_y, "below"), sat_ids)
                band_ids.extend(sat_ids)
                y += n["_slot_h"] + row_gap
            if ci < len(band) - 1:
                # gaps[i] is "the gap between original columns i and i+1" — on a
                # snaked (reversed) band the next column in *traversal* order is the
                # lower-indexed one, so the right gap to use is keyed by the smaller
                # of the two original indices, not by `c` itself.
                nxt = band[ci + 1]
                gap_i = min(c, nxt)
                x += col_w[c] + (gaps[gap_i] if gap_i < len(gaps) else 0)
            else:
                x += col_w[c]
        band_widths.append(x)
        band_item_ids.append(band_ids)
        if len(bands) > 1:
            BAND_RECORDS.append((f"{_band_label(band_key)} row {bi + 1}/{len(bands)}", band_ids))
            WRAPS.append((band_key or "top", bi, band_ids))
        # small2 review fault #10 (a nested fan-out box much taller than its own row siblings,
        # widening the empty band under the shorter ones): WRAP_ROW_GAP (130px) reserves room for
        # a routed cross-row connector with its own label — needed when a wrapped chain's edges
        # actually cross the row gutter (top-level/section wraps, or a nested chain that still has
        # internal edges). A nested *fan-out* with no edges between its children at all (the exact
        # condition that put them in one "row" to begin with) never routes anything through this
        # gutter, so paying the same 130px here only inflates the parent box for no reason —
        # use the tight nested row gap instead.
        between_gap = WRAP_ROW_GAP if (not nested or gedges) else row_gap
        band_y += max_bh + (between_gap if bi < len(bands) - 1 else (60 if back else 0))
    gw = max(band_widths) if band_widths else 0
    gh = band_y
    top = min((py for _, py in pos.values()), default=0.0)
    if top < 0:  # a centred fan-in column (above) reaches over the band's top edge
        pos = {k: (px, py - top) for k, (px, py) in pos.items()}
        gh -= top
    # small2 review, faults #7/#10 ("empty bands", a box much wider/narrower than its row
    # siblings): every band used to start flush-left at x=0 regardless of the others' widths, so
    # a row narrower than its widest sibling row left all of its own slack on the right —
    # visually a blank corner, exactly what BAND_WIDTH_RATIO_WARN already names but never fixed.
    # Centering each band within the group's own final width turns one lopsided gap into two
    # balanced margins — closer to how a hand-drawn page centers a short last line — without
    # changing which boxes are on which row (the warning can still fire; this only changes where
    # the slack sits, which is the actual visual fault a reader sees).
    if len(bands) > 1:
        for bi, ids in enumerate(band_item_ids):
            offset = (gw - band_widths[bi]) / 2
            if offset > 0.5:
                for nid in ids:
                    px, py = pos[nid]
                    pos[nid] = (px + offset, py)
    return pos, gw, gh


# ---------------------------------------------------------------- placing
def place(spec: Spec, b: Builder, n: dict, sx: float, sy: float, boxes: dict,
          note_boxes: dict | None = None, header_boxes: dict | None = None) -> None:
    """sx, sy = top-left of the node's own box (no separate note slot above it any more —
    see measure()'s note comment; note_boxes is kept only so callers built around the old
    signature still work, it's never populated now). `_box_dx/_box_dy` move the box inside its
    slot when an open end's red marker needs a strip of room above or below it, or when a
    reverse tree is stacked over it (see layout_group)."""
    _prev_owner, b.owner = b.owner, n["id"]
    try:
        _place_body(spec, b, n, sx, sy, boxes, note_boxes, header_boxes)
    finally:
        b.owner = _prev_owner


def _place_body(spec: Spec, b: Builder, n: dict, sx: float, sy: float, boxes: dict,
                note_boxes: dict | None = None, header_boxes: dict | None = None) -> None:
    x, y = sx + n.get("_box_dx", 0.0), sy + n.get("_box_dy", 0.0)
    w, h, pad = n["_w"], n["_h"], n["_pad"]
    section = n.get("_section", False)
    # visual-diff.md #1-#3: a box with a parent (depth > 0) defaults to a thin dashed line — only
    # the outermost box of a cluster (depth 0, or a section) stays a heavy solid line. A spec can
    # still force either explicitly via "dashed".
    depth = n.get("_depth", 0)
    default_dashed = depth > 0 and not n.get("leaf")
    # A leaf is quieter than a step on the path but is still a real, closed end, so it keeps a
    # plain solid outline at the thin weight rather than the dashed one nesting uses.
    stroke_w = 1 if (depth > 0 or n.get("leaf")) else 2
    b.rect(f"box_{n['id']}", x, y, w, h, dashed=n.get("dashed", default_dashed), stroke_width=stroke_w)
    boxes[n["id"]] = (x, y, w, h)
    ty = y + pad
    tw_ = text_w("\n".join(n["_title_lines"]), n["_tsize"])
    b.text(f"title_{n['id']}", x + (w - tw_) / 2, ty, n["_title_lines"], n["_tsize"], align="center")
    ty += block_h(n["_title_lines"], n["_tsize"])
    if n["_note_lines"]:
        # Review note, fixed in place right under the title (see measure()'s comment) — same
        # left-margin rule as the description below it, just in red.
        ty += HEAD_GAP
        nw = text_w("\n".join(n["_note_lines"]), SIZE_BODY)
        nx = x + max(pad, (w - nw) / 2) if spec.kids(n) else x + pad
        b.text(f"note_{n['id']}", nx, ty, n["_note_lines"], SIZE_BODY, color=RED)
        ty += block_h(n["_note_lines"], SIZE_BODY)
    if n["_desc_lines"]:
        ty += HEAD_GAP
        dw = text_w("\n".join(n["_desc_lines"]), SIZE_BODY)
        # descriptions are left-aligned; in a box wider than the text, centre the block
        dx = x + max(pad, (w - dw) / 2) if spec.kids(n) else x + pad
        b.text(f"desc_{n['id']}", dx, ty, n["_desc_lines"], SIZE_BODY)
        ty += block_h(n["_desc_lines"], SIZE_BODY)
    if spec.kids(n) and header_boxes is not None:
        # The box's own title/description text sits in [y, ty) above its children. A box's
        # full rectangle is deliberately exempt as an obstacle for its own descendants' arrows
        # (route() has to let an edge leave a nested child without "hitting" the parent it sits
        # inside) — but that exemption used to also cover this header text, so an arrow attached
        # only to a nested child (not to this box itself) could be routed straight across the
        # parent's own heading/description on its way out (run8 review: the "Audio Comes In"
        # box's fmt->preroll label drawn through its own "Never touches the shared session..."
        # sentence). Track the header's own rect separately so it stays a real obstacle for
        # everyone except an edge actually bound to this box.
        header_boxes[n["id"]] = (x, y, w, ty - y)
    if "_group" in n:
        pos, gw, gh = n["_group"]
        gx = x + (w - gw) / 2
        gy = ty + (SECTION_TITLE_GAP if section else CHILD_GAP)
        for k in spec.kids(n):
            px, py = pos[k["id"]]
            place(spec, b, k, gx + px, gy + py, boxes, note_boxes, header_boxes)
    if n["_story_lines"]:
        # "The story" (SKILL.md) — plain text pinned to the box's own bottom edge (measure()
        # already reserved exactly STORY_GAP + _story_h of room for it there), never a box of
        # its own on the canvas (see STORY_INSET's comment: review rule #5, "one line of plain
        # text inside the box, not a bordered strip"). Same left-margin rule as the description
        # just above it (centre in a wide box with nested children, else hug the body's own
        # left margin) so the two blocks share one left edge instead of two different insets.
        sh = n["_story_h"]
        sy_ = y + h - pad - sh
        sw_ = w - 2 * STORY_INSET
        tw2 = text_w("\n".join(n["_story_lines"]), SIZE_STORY)
        sx_ = x + (max(STORY_INSET, (w - tw2) / 2) if spec.kids(n) else STORY_INSET)
        b.text(f"storytext_{n['id']}", sx_, sy_, n["_story_lines"], SIZE_STORY)
    if n["_open_in_lines"] or n["_open_out_lines"]:
        place_open_marks(b, n, x, y, boxes)


def place_open_marks(b: Builder, n: dict, x: float, y: float, boxes: dict) -> None:
    """Draw the red "from ? (not traced yet)" marker for each unresolved open end of this box:
    one or two lines of red text with a short red arrow between it and the box, in the strip
    measure() already reserved. An open end is a visible hole in the picture, never a dangling
    arrow and never silence — and its footprint is registered as an obstacle so no other arrow
    is routed through it."""
    w, h = n["_w"], n["_h"]
    in_below = n.get("_open_in_side") == "below"
    both_below = in_below and n["_open_out_lines"]
    for kind, lines in (("in", n["_open_in_lines"]), ("out", n["_open_out_lines"])):
        if not lines:
            continue
        th = block_h(lines, SIZE_BODY)
        tw_ = text_w("\n".join(lines), SIZE_BODY)
        # With one marker on each side the arrow sits in the middle of the box's edge; with
        # both of them underneath, they take a quarter-width each so they never share a line.
        frac = 0.5 if not both_below else (0.25 if kind == "in" else 0.75)
        cx = x + w * frac
        if kind == "in" and not in_below:
            ty = y - n["_open_in_h"]
            p0, p1 = (cx, ty + th + OPEN_MARK_GAP), (cx, y - ARROW_GAP)
            strip = (cx - tw_ / 2, ty, tw_, y - ty)
        else:
            # Below the box: the out marker sits directly under it, an input marker pushed
            # down here (its own space above is taken by a reverse tree) goes under that.
            top = y + h + (n["_open_out_h"] if kind == "in" else 0.0)
            ty = top + OPEN_MARK_ARROW + OPEN_MARK_GAP
            p_box, p_free = (cx, top + ARROW_GAP), (cx, top + OPEN_MARK_ARROW)
            p0, p1 = (p_free, p_box) if kind == "in" else (p_box, p_free)
            strip = (cx - tw_ / 2, top, tw_, (ty + th) - top)
        b.text(f"openmark_{kind}_{n['id']}", cx - tw_ / 2, ty, lines, SIZE_BODY,
               align="center", color=RED, w=tw_)
        aid = f"openend_{kind}_{n['id']}"
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        minx, miny = min(0.0, dx), min(0.0, dy)  # keep (x, y) the real top-left, same as add_arrow
        el = b._base(aid, "arrow", p0[0] + minx, p0[1] + miny, abs(dx) or 1, abs(dy) or 1)
        el["points"] = [[round(-minx, 2), round(-miny, 2)], [round(dx - minx, 2), round(dy - miny, 2)]]
        _bind_open_arrow(b, el, n, (x, y, w, h), p1 if kind == "in" else p0, kind)
        boxes[f"__open_{kind}_{n['id']}__"] = strip


def _bind_open_arrow(b: Builder, el: dict, n: dict, box: tuple, edge_pt: tuple, kind: str) -> None:
    """Attach an open end's marker arrow to the box at the one end that has a box: the other end
    is the hole itself. check() knows this shape by the element's own id prefix."""
    bx, by, bw, bh = box
    binding = {"elementId": f"box_{n['id']}", "focus": 0, "gap": ARROW_GAP,
               "fixedPoint": [round((edge_pt[0] - bx) / bw, 4), round((edge_pt[1] - by) / bh, 4)],
               "mode": "orbit"}
    el.update({
        "strokeColor": RED, "strokeWidth": 1, "lastCommittedPoint": None,
        "startBinding": None if kind == "in" else binding,
        "endBinding": binding if kind == "in" else None,
        "startArrowhead": None, "endArrowhead": "arrow",
        "elbowed": True, "fixedSegments": None, "startIsSpecial": None, "endIsSpecial": None,
    })
    b.by_id[f"box_{n['id']}"]["boundElements"].append({"id": el["id"], "type": "arrow"})


# ---------------------------------------------------------------- routing
def _hits(seg, box, pad=6) -> bool:
    (x1, y1), (x2, y2) = seg
    bx, by, bw, bh = box
    bx, by, bw, bh = bx - pad, by - pad, bw + 2 * pad, bh + 2 * pad
    lo_x, hi_x = min(x1, x2), max(x1, x2)
    lo_y, hi_y = min(y1, y2), max(y1, y2)
    return lo_x < bx + bw and hi_x > bx and lo_y < by + bh and hi_y > by


def _seg_cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _seg_intersect(p1, p2, p3, p4) -> bool:
    """True only for a proper interior crossing (an X), not a shared endpoint or a
    touch — two elbow arrows meeting at the same box edge is normal, not a crossing."""
    d1, d2 = _seg_cross(p3, p4, p1), _seg_cross(p3, p4, p2)
    d3, d4 = _seg_cross(p1, p2, p3), _seg_cross(p1, p2, p4)
    return (d1 > 0) != (d2 > 0) and (d1 != 0 and d2 != 0) and \
           (d3 > 0) != (d4 > 0) and (d3 != 0 and d4 != 0)


def geometry_check(spec: Spec, boxes: dict, note_boxes: dict, arrow_paths: list[tuple[int, dict, list]],
                    header_boxes: dict | None = None):
    """Reuses build_flow's own obstacle-skip logic (an edge's own endpoints and
    their ancestors are exempt) to find (1) an arrow drawn through a box or a red
    note it isn't attached to, and (2) two arrows whose polylines actually cross."""
    box_hits: list[tuple[str, str]] = []
    for idx, e, pts in arrow_paths:
        aid = f"arrow_{idx}_{e['from']}_{e['to']}"
        skip = {e["from"], e["to"], *spec.ancestors(e["from"]), *spec.ancestors(e["to"]),
                f"__stub_{idx}o__", f"__stub_{idx}i__"}  # a stub's own reserved footprint is
                # never a collision against its own two halves — only a *different* edge's
                # path running through it is a real fault.
        segs = list(zip(pts, pts[1:]))
        for nid, bx in boxes.items():
            if nid not in skip and any(_hits(s, bx) for s in segs):
                box_hits.append((aid, nid))
        for nid, bx in note_boxes.items():
            if nid not in skip and any(_hits(s, bx, pad=2) for s in segs):
                box_hits.append((aid, f"note of {nid}"))
        # Header text is only exempt for an edge actually bound to that container (see route());
        # a nested child's own edge must still clear its parent's title/description.
        for nid, hb in (header_boxes or {}).items():
            if nid not in (e["from"], e["to"]) and any(_hits(s, hb, pad=2) for s in segs):
                box_hits.append((aid, f"header of {nid}"))
    arrow_crossings: list[tuple[str, str]] = []
    for i in range(len(arrow_paths)):
        idx_i, ei, pi = arrow_paths[i]
        ends_i = {ei["from"], ei["to"]}
        segs_i = list(zip(pi, pi[1:]))
        for j in range(i + 1, len(arrow_paths)):
            idx_j, ej, pj = arrow_paths[j]
            if ends_i & {ej["from"], ej["to"]}:
                continue  # sharing an endpoint box — meeting there is normal, not a crossing
            segs_j = list(zip(pj, pj[1:]))
            if any(_seg_intersect(a1, a2, b1, b2) for a1, a2 in segs_i for b1, b2 in segs_j):
                arrow_crossings.append((f"arrow_{idx_i}_{ei['from']}_{ei['to']}",
                                         f"arrow_{idx_j}_{ej['from']}_{ej['to']}"))
    return box_hits, arrow_crossings


def _overlap_len(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def border_hug_check(spec: Spec, boxes: dict, arrow_paths: list[tuple[int, dict, list]]):
    """visual-diff.md #8: a wire that runs parallel to a box's border for a long stretch
    (close enough that a reader can't tell it's a separate line) reads as a second, fainter
    outline on the box — a duplicate frame — even though it never technically crosses the
    box (so geometry_check's own `_hits`/pad=6 box-clip test doesn't catch it; that test is
    about a line passing *through* a box, not skimming just outside one edge of it).
    Returns [(arrow_id, box_id, overlap_px)], one entry per (arrow, box) pair that hugs,
    keeping the longest overlap found for that pair."""
    best: dict[tuple[str, str], float] = {}
    for idx, e, pts in arrow_paths:
        aid = f"arrow_{idx}_{e['from']}_{e['to']}"
        skip = {e["from"], e["to"], *spec.ancestors(e["from"]), *spec.ancestors(e["to"]),
                f"__stub_{idx}o__", f"__stub_{idx}i__"}
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            horiz = abs(y1 - y2) < 1e-6
            vert = abs(x1 - x2) < 1e-6
            if not (horiz or vert):
                continue
            for nid, (bx, by, bw, bh) in boxes.items():
                if nid in skip:
                    continue
                if horiz:
                    lo_x, hi_x = min(x1, x2), max(x1, x2)
                    for edge_y in (by, by + bh):
                        if abs(y1 - edge_y) <= BORDER_HUG_TOL:
                            ov = _overlap_len(lo_x, hi_x, bx, bx + bw)
                            if ov >= BORDER_HUG_MIN_LEN:
                                key = (aid, nid)
                                best[key] = max(best.get(key, 0), ov)
                else:
                    lo_y, hi_y = min(y1, y2), max(y1, y2)
                    for edge_x in (bx, bx + bw):
                        if abs(x1 - edge_x) <= BORDER_HUG_TOL:
                            ov = _overlap_len(lo_y, hi_y, by, by + bh)
                            if ov >= BORDER_HUG_MIN_LEN:
                                key = (aid, nid)
                                best[key] = max(best.get(key, 0), ov)
    return [(aid, nid, ov) for (aid, nid), ov in best.items()]


def parallel_gap_check(arrow_paths: list[tuple[int, dict, list]]):
    """visual-diff.md #6/#10: two axis-aligned segments from *different* edges that run
    side by side, overlapping for a real stretch, closer together than MIN_PARALLEL_GAP —
    close enough to read as one thick line or to stack their labels — but that never
    technically cross (so arrow_crossings in geometry_check never fires on them; a crossing
    needs an actual X, not two lines running parallel a few px apart). Two edges sharing an
    endpoint box routinely run side-by-side right at that box, so those pairs are skipped the
    same way arrow_crossings skips them. Returns [(aid1, aid2, gap_px)], closest gap kept per pair."""
    segs = []
    for idx, e, pts in arrow_paths:
        aid = f"arrow_{idx}_{e['from']}_{e['to']}"
        ends = {e["from"], e["to"]}
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if abs(y1 - y2) < 1e-6:
                segs.append((aid, ends, "h", y1, min(x1, x2), max(x1, x2)))
            elif abs(x1 - x2) < 1e-6:
                segs.append((aid, ends, "v", x1, min(y1, y2), max(y1, y2)))
    best: dict[tuple[str, str], float] = {}
    for i in range(len(segs)):
        aid_i, ends_i, o_i, c_i, lo_i, hi_i = segs[i]
        for j in range(i + 1, len(segs)):
            aid_j, ends_j, o_j, c_j, lo_j, hi_j = segs[j]
            if aid_i == aid_j or o_i != o_j or ends_i & ends_j:
                continue
            gap = abs(c_i - c_j)
            if 0 < gap < MIN_PARALLEL_GAP and _overlap_len(lo_i, hi_i, lo_j, hi_j) >= BORDER_HUG_MIN_LEN:
                key = tuple(sorted((aid_i, aid_j)))
                if key not in best or gap < best[key]:
                    best[key] = gap
    return [(a, c, g) for (a, c), g in best.items()]


def _v_separated(S: tuple, T: tuple) -> bool:
    """True if two boxes' y-ranges are cleanly separated (one fully above the other, with
    arrow-sized room between) — the same test route() uses to pick its "stacked vertically"
    branch over the "loop back" one. build_report() reuses this exact test so a forward edge
    that crosses a wrapped-row boundary (every row restarts its own x at 0, so the target can
    sit at a smaller x than the source) is never counted as a real loop-back just because of its
    x-position — only an edge whose boxes actually share y-range and whose target is genuinely to
    the left is a loop-back (run7 LIMITATIONS #3: a forward edge flagged as "loops back across
    96% of the canvas" when route() had already sent it cleanly down through the row's gutter)."""
    _, sy, _, sh = S
    _, ty, _, th = T
    return ty >= sy + sh + 10 or ty + th <= sy - 10


def route(spec: Spec, boxes: dict, note_boxes: dict, e: dict, lane_counter: list[int],
          header_boxes: dict | None = None):
    """Returns (pts, ok). ok is False if every candidate path still clips an
    obstacle — the caller reports those as layout warnings instead of hiding them."""
    a, z = e["from"], e["to"]
    S, T = boxes[a], boxes[z]
    sx, sy, sw, sh = S
    tx, ty, tw_, th = T
    skip = {a, z, *spec.ancestors(a), *spec.ancestors(z)}
    obstacles = [bx for nid, bx in boxes.items() if nid not in skip]
    obstacles += [bx for nid, bx in note_boxes.items() if nid not in skip]
    # A container's own header text stays an obstacle even for an edge whose "from"/"to" is one
    # of its *descendants* (the ancestor-exemption above only exists so a nested child's own box
    # isn't flagged as colliding with the parent it sits inside) — only exempt it when the edge
    # is actually bound to that box itself.
    obstacles += [hb for nid, hb in (header_boxes or {}).items() if nid not in (a, z)]
    via = e.get("via")  # "above" | "below": force which side a lane is pushed to

    def clear(pts):
        segs = list(zip(pts, pts[1:]))
        # ignore the first/last few px so touching the own box edge is fine
        return not any(_hits(s, o) for s in segs for o in obstacles)

    G = ARROW_GAP

    # Cardinal points (the owner's term for the middle of each of a box's four sides): the owner
    # attaches an arrow to the middle of a side. A side with ONE incoming arrow, and every arrow of
    # a fan-in column (similar boxes stacked on one side), land on that side's middle — the column
    # then meets at one shared point. Different boxes side by side on one side (e.g. two unrelated
    # producers above a hub) keep their own straight, parallel arrows.
    def _side_count(side: str) -> int:
        n = 0
        for e2 in spec.edges:
            if e2["to"] != z or e2["from"] not in boxes:
                continue
            ox, oy, ow, oh = boxes[e2["from"]]
            if side == "left" and ox + ow <= tx:
                n += 1
            elif side == "top" and oy + oh <= ty:
                n += 1
            elif side == "bottom" and oy >= ty + th:
                n += 1
        return n

    to_cardinal_h = (a, z) in FANIN_PAIRS or _side_count("left") == 1
    if tx + tw_ <= sx - 10 and not via:
        # Target to the LEFT (a snaked row reads right-to-left, e.g. a reply flowing back): draw it
        # like the left-to-right case, mirrored — straight from the source's left cardinal point to
        # the target's right one when they line up, else one elbow — instead of a loop around the
        # boxes (2026-11-24, the whole-system diagram's return row).
        lo, hi = max(sy, ty), min(sy + sh, ty + th)
        cy = ty + th / 2
        if hi - lo >= 24:
            yy = cy if lo + 12 <= cy <= hi - 12 else (lo + hi) / 2
            pts = [(sx - G, yy), (tx + tw_ + G, yy)]
            if clear(pts):
                return pts, True
        y1, y2 = sy + sh / 2, ty + th / 2
        for mx in ((sx + tx + tw_) / 2, sx - 40, tx + tw_ + 40):
            pts = [(sx - G, y1), (mx, y1), (mx, y2), (tx + tw_ + G, y2)]
            if clear(pts):
                return pts, True
    if tx >= sx + sw + 10 and not via:
        # Symmetric bus (owner's drawing, 2026-11-24). FAN-IN: a column of similar boxes feeding
        # one hub — every arrow leaves its own box at the middle of its right side, they all meet
        # one shared vertical trunk halfway to the hub, and enter at the hub's left cardinal point.
        # FAN-OUT: one box feeding a column of boxes — the arrows leave from ONE point (its right
        # cardinal point), run to one shared trunk, then split to each target's cardinal point.
        y1c, y2c = sy + sh / 2, ty + th / 2
        fin = [e2["from"] for e2 in spec.edges
               if e2["to"] == z and (e2["from"], z) in FANIN_PAIRS and e2["from"] in boxes]
        # targets stacked in one column = same centre x (boxes in a column differ in width)
        fout = [e2["to"] for e2 in spec.edges
                if e2["from"] == a and e2["to"] in boxes
                and abs(boxes[e2["to"]][0] + boxes[e2["to"]][2] / 2 - (tx + tw_ / 2)) < 3]
        def _clear_for(pts, src, dst):
            # like clear(), but for ANOTHER member of the group: its own two boxes are not obstacles
            ex = {src, dst, *spec.ancestors(src), *spec.ancestors(dst)}
            obs = [bx for nid, bx in boxes.items() if nid not in ex]
            obs += [bx for nid, bx in note_boxes.items() if nid not in ex]
            obs += [hb for nid, hb in (header_boxes or {}).items() if nid not in (src, dst)]
            return not any(_hits(s_, o) for s_ in zip(pts, pts[1:]) for o in obs)

        def _bus(src, dst, mx_):
            ax, ay, aw, ah = boxes[src]
            bx_, by_, bw_, bh_ = boxes[dst]
            ya, yb = ay + ah / 2, by_ + bh_ / 2
            if abs(ya - yb) < 2:
                return [(ax + aw + G, yb), (bx_ - G, yb)]
            return [(ax + aw + G, ya), (mx_, ya), (mx_, yb), (bx_ - G, yb)]

        group = None
        if (a, z) in FANIN_PAIRS and len(fin) >= 2:
            left_x = max(boxes[f][0] + boxes[f][2] for f in fin)
            group = [(f, z) for f in fin]
            right_x = tx
        elif len(fout) >= 2:
            left_x = sx + sw
            group = [(a, t2) for t2 in fout]
            right_x = min(boxes[t2][0] for t2 in fout)
        if group:
            # One trunk x for the WHOLE group: the first candidate where every member's path is
            # clear (a tower hanging over the gap used to push one member onto its own detour).
            span = right_x - left_x
            for mx in (left_x + span / 2, left_x + span / 3, left_x + span * 2 / 3,
                       left_x + 40, right_x - 40):
                if all(_clear_for(_bus(s_, d_, mx), s_, d_) for s_, d_ in group):
                    return _bus(a, z, mx), True
    if tx >= sx + sw + 10:  # target to the right: main left-to-right case
        lo, hi = max(sy, ty), min(sy + sh, ty + th)
        cy = ty + th / 2
        # A cardinal-point arrow whose source doesn't reach the target's middle height takes the
        # elbow below (it ends on the middle of the side) instead of a straight line off-centre.
        straight_ok = not to_cardinal_h or lo + 12 <= cy <= hi - 12
        if not via and hi - lo >= 24 and straight_ok:
            yy = cy if to_cardinal_h else (lo + hi) / 2
            pts = [(sx + sw + G, yy), (tx - G, yy)]
            if clear(pts):
                return pts, True
        y1, y2 = sy + sh / 2, ty + th / 2
        if not via:
            for mx in ((sx + sw + tx) / 2, tx - 40, sx + sw + 40):
                pts = [(sx + sw + G, y1), (mx, y1), (mx, y2), (tx - G, y2)]
                if clear(pts):
                    return pts, True
        x1, x2 = sx + sw + 30, tx - 30
        y_lo, y_hi = min(sy, ty), max(sy + sh, ty + th)  # this edge's own row(s) only —
        # a box from an unrelated wrapped row that merely happens to reuse the same x
        # range (every row restarts x at 0) must never be treated as an obstacle here
        band = [o for o in obstacles if o[0] < x2 and o[0] + o[2] > x1 and o[1] < y_hi and o[1] + o[3] > y_lo]
        above = min([o[1] for o in band] + [y1, y2]) - 40
        below = max([o[1] + o[3] for o in band] + [y1, y2]) + 40
        if via == "above":
            candidates = [above, above - 60, above - 120]
        elif via == "below":
            candidates = [below, below + 60, below + 120]
        else:
            first = above if abs(above - y1) + abs(above - y2) <= abs(below - y1) + abs(below - y2) else below
            second = below if first is above else above
            candidates = [first, second, first - 80, second + 80]
        for lane in candidates:
            pts = [(sx + sw + G, y1), (x1, y1), (x1, lane), (x2, lane), (x2, y2), (tx - G, y2)]
            if clear(pts):
                return pts, True
        return [(sx + sw + G, y1), (x1, y1), (x1, candidates[0]), (x2, candidates[0]), (x2, y2), (tx - G, y2)], False
    if _v_separated(S, T):  # stacked vertically (incl. wrapped rows)
        down = ty >= sy + sh + 10
        ys, ye = (sy + sh + G, ty - G) if down else (sy - G, ty + th + G)
        lo, hi = max(sx, tx), min(sx + sw, tx + tw_)
        if not via and hi - lo >= 24:
            xx = (lo + hi) / 2
            cx = tx + tw_ / 2
            if _side_count("top" if down else "bottom") == 1 and lo + 12 <= cx <= hi - 12:
                xx = cx
            pts = [(xx, ys), (xx, ye)]
            if clear(pts):
                return pts, True
        x1, x2 = sx + sw / 2, tx + tw_ / 2
        # ys/ye are already shrunk by ARROW_GAP off the real box edges, so a gutter
        # that exactly touches sy+sh/ty used to miss this filter by a few px and
        # silently fall through to the unclear midpoint fallback below — widen by
        # ARROW_GAP to match what ys/ye actually shrunk off of.
        lo_y, hi_y = min(ys, ye) - G, max(ys, ye) + G
        gutters = [(g0 + g1) / 2 for g0, g1 in ROW_GUTTERS if g0 >= lo_y - 1 and g1 <= hi_y + 1]
        # nudge the gutter crossing a little further in each time a "stacked"
        # edge actually uses one, so several sibling edges that all cross the
        # same row gutter to the same downstream box (e.g. two decisions
        # feeding one hub) land on distinct lanes instead of retracing the same
        # line and stacking their labels on top of each other.
        k = LANE_STEP * lane_counter[0]
        offsets = (k, -k, 0) if k else (0,)  # try the shifted lane first once staggered,
                                               # so a later edge doesn't just re-pick the
                                               # unshifted lane an earlier edge already took
        staggered = [g + d for g in gutters for d in offsets] if gutters else []
        # near_from/near_to are always relative to the "from"/"to" box regardless of whether
        # this edge goes down or up (ys is always derived from sy, ye always from ty) — via
        # picks which one gets tried first instead of the fixed 0.25-then-0.75 default, the
        # one lever run7 LIMITATIONS #3 found had "no effect" on a stacked/wrapped-row edge.
        near_from, near_to = ys + (ye - ys) * 0.25, ys + (ye - ys) * 0.75
        mid = [near_to, near_from] if via == "below" else [near_from, near_to]
        candidates = staggered + [(ys + ye) / 2] + mid
        for my in candidates:
            pts = [(x1, ys), (x1, my), (x2, my), (x2, ye)]
            if clear(pts):
                if my in staggered:
                    lane_counter[0] += 1
                return pts, True
        # The straight centre column is blocked — typically a sibling sitting
        # directly below the source (two boxes stacked in one column) or a box
        # sitting directly above the target, because a wrapped row restarts its
        # own x=0 so an unrelated early box can land exactly under a late one
        # from the row above (see run4 LIMITATIONS #1). Exit each box from
        # whichever side has nothing else at that height, cross entirely through
        # the row gutter (the one strip guaranteed to hold no box), and enter
        # the other box the same way — same lane-push idea as the loop-back
        # fallback below, just anchored to each box's own row instead of one lane.
        my0 = gutters[0] if gutters else (ys + ye) / 2
        row_s = [o for o in obstacles if o[1] < sy + sh and o[1] + o[3] > sy]
        row_t = [o for o in obstacles if o[1] < ty + th and o[1] + o[3] > ty]
        exits_s = [(sx + sw + G, max([o[0] + o[2] for o in row_s] + [sx + sw]) + 40),
                   (sx - G, min([o[0] for o in row_s] + [sx]) - 40)]
        exits_t = [(tx - G, min([o[0] for o in row_t] + [tx]) - 40),
                   (tx + tw_ + G, max([o[0] + o[2] for o in row_t] + [tx + tw_]) + 40)]
        for my in (my0 + k, my0 - k, my0):
            for s_edge, lane_s in exits_s:
                for t_edge, lane_t in exits_t:
                    pts = [(s_edge, sy + sh / 2), (lane_s, sy + sh / 2), (lane_s, my),
                           (lane_t, my), (lane_t, ty + th / 2), (t_edge, ty + th / 2)]
                    if clear(pts):
                        lane_counter[0] += 1
                        return pts, True
        return [(x1, ys), (x1, my0), (x2, my0), (x2, ye)], False
    # target to the left (loop back): go under both boxes, or over them if under is blocked
    x1, x2 = sx + sw / 2, tx + tw_ / 2
    y_lo, y_hi = min(sy, ty) - 60, max(sy + sh, ty + th) + 60  # same-row(s) obstacles only (see above)
    band = [o for o in obstacles if o[0] < max(x1, x2) + 20 and o[0] + o[2] > min(x1, x2) - 20
            and o[1] < y_hi and o[1] + o[3] > y_lo]
    k = LANE_STEP * lane_counter[0]
    lane_counter[0] += 1
    floor = max([o[1] + o[3] for o in band] + [sy + sh, ty + th])
    under = [(x1, sy + sh + G), (x1, floor + 30 + k), (x2, floor + 30 + k), (x2, ty + th + G)]
    ceil = min([o[1] for o in band] + [sy, ty])
    over = [(x1, sy - G), (x1, ceil - 30 - k), (x2, ceil - 30 - k), (x2, ty - G)]
    order = (over, under) if via == "above" else (under, over)
    for pts in order:
        if clear(pts):
            return pts, True
    # both blocked: leave from the sides and go around everything underneath/above, and
    # try pushing the lane further out a couple of times before giving up on this edge
    for extra in (0, 60, 120):
        lane = (floor if via != "above" else ceil) + (30 + k + extra if via != "above" else -(30 + k + extra))
        pts = [(sx + sw + G, sy + sh / 2), (sx + sw + 24, sy + sh / 2), (sx + sw + 24, lane),
               (tx - 24, lane), (tx - 24, ty + th / 2), (tx - G, ty + th / 2)]
        if clear(pts):
            return pts, True
    return pts, False


LABEL_GAP = 6  # visual-diff.md #7: clearance between a label's own text block and the line it
                # sits beside — the owner's hand-drawn labels sit clear above/below or beside
                # their arrow, never centred directly on the stroke (dots/dashes visibly running
                # through the letters otherwise). Offset every label off its line by this much
                # past half the label's own block size, instead of centring text on top of it.


def _seg_orientation(p, q) -> str:
    return "h" if abs(p[1] - q[1]) <= abs(p[0] - q[0]) else "v"


def label_anchor(pts):
    """Where an arrow's label sits: the middle point/segment of its path, plus which way that
    segment runs ("h"/"v") so the caller can nudge the label off the line rather than centring
    text on top of the stroke."""
    n = len(pts)
    if n % 2 == 1:
        i = n // 2
        ref = (pts[i - 1], pts[i]) if i > 0 else (pts[i], pts[i + 1])
        return pts[i], _seg_orientation(*ref)
    p, q = pts[n // 2 - 1], pts[n // 2]
    return ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2), _seg_orientation(p, q)


def add_arrow(b: Builder, idx: int, e: dict, pts, boxes, label_boxes: list | None = None) -> None:
    _prev_owner, b.owner = b.owner, ("edge", e["from"], e["to"])
    try:
        _add_arrow_body(b, idx, e, pts, boxes, label_boxes)
    finally:
        b.owner = _prev_owner


def _add_arrow_body(b: Builder, idx: int, e: dict, pts, boxes, label_boxes: list | None = None) -> None:
    aid = f"arrow_{idx}_{e['from']}_{e['to']}"
    x0, y0 = pts[0]
    raw = [(px - x0, py - y0) for px, py in pts]
    xs, ys = [p[0] for p in raw], [p[1] for p in raw]
    minx, miny = min(xs), min(ys)
    # normalise so the element's own (x, y) is the true top-left of its bounding box —
    # a path that nets left/up from its start point (e.g. a loop-back) otherwise leaves
    # points[0] off-corner, which silently inflates the canvas bounding box (Excalidraw's
    # own export, and any bbox computed from x+width, both trust x,width as the real box)
    rel = [[round(px - minx, 2), round(py - miny, 2)] for px, py in raw]
    el = b._base(aid, "arrow", x0 + minx, y0 + miny, max(xs) - minx, max(ys) - miny)
    style = e.get("style", "solid")
    S, T = boxes[e["from"]], boxes[e["to"]]

    def binding(nid, box, p):
        bx, by, bw, bh = box
        fp = [round((p[0] - bx) / bw, 4), round((p[1] - by) / bh, 4)]
        return {"elementId": f"box_{nid}", "focus": 0, "gap": ARROW_GAP, "fixedPoint": fp, "mode": "orbit"}

    el.update({
        "strokeStyle": style, "points": rel, "lastCommittedPoint": None,
        "startBinding": binding(e["from"], S, pts[0]), "endBinding": binding(e["to"], T, pts[-1]),
        "startArrowhead": None, "endArrowhead": "arrow",
        "elbowed": True, "fixedSegments": None, "startIsSpecial": None, "endIsSpecial": None,
    })
    for nid in (e["from"], e["to"]):
        b.by_id[f"box_{nid}"]["boundElements"].append({"id": aid, "type": "arrow"})
    if edge_label(e):
        lines = edge_label(e).split("\n")
        lw = text_w(edge_label(e), SIZE_LABEL)
        lh = block_h(lines, SIZE_LABEL)
        (cx, cy), orient = label_anchor(pts)
        if orient == "h":
            cy -= lh / 2 + LABEL_GAP
        else:
            cx += lw / 2 + LABEL_GAP
        # Deliberately NOT bound to the arrow (no containerId/labelPosition, not added to the
        # arrow's own boundElements): a label bound that way is an Excalidraw "arrow label",
        # and its exported position is *recomputed from the arrow's own geometry at render
        # time* — it ignores whatever x/y we store on the text element, snapping straight back
        # to dead-centre on the line regardless of the offset above (confirmed by rendering: the
        # offset changed nothing until this). A free-floating text element, positioned exactly
        # where we want and never touched by Excalidraw's own label layout, is the only way to
        # get the owner's "offset clear of the stroke" look (visual-diff.md #7) out of a static
        # export. Loses the live-drag-follows-the-arrow behaviour in the app; worth it for the
        # picture.
        b.text(f"label_{aid}", cx - lw / 2, cy - lh / 2, lines, SIZE_LABEL, align="center", w=lw)
        if label_boxes is not None:
            label_boxes.append((aid, cx - lw / 2, cy - lh / 2, lw, lh))


def _short_title(spec: "Spec", nid: str) -> str:
    """Plain-English part of a box's title, for a connector-stub's own label (visual-diff.md
    #5/#6/#12) — "Back To Listening (nothing sent)" -> "Back To Listening", never the raw id."""
    t = (spec.nodes.get(nid, {}).get("title") or nid).split("\n")[0]
    return t.split(" (")[0].strip()


def add_stub_pair(b: Builder, idx: int, e: dict, spec: "Spec", boxes: dict, direction: int,
                   label_boxes: list | None = None) -> tuple[list, list]:
    """Replaces one long trunk line across a wrapped row's gutter with two short connector
    stubs — one leaving the source box naming where it continues, one arriving at the target
    box naming where it came from — the way a hand-drawn diagram uses an off-page connector
    instead of one wire stretched across empty space (visual-diff.md #5, #6, #12).
    `direction`: +1 if the target sits in a later (lower) wrapped row than the source, -1 if
    earlier. Returns (pts_out, pts_in, reserved_out, reserved_in) for the caller's own
    arrow_paths/report bookkeeping — each `reserved_*` is a (x, y, w, h) box covering that one
    stub's own short line *and* its label, kept separate (not unioned into one span across both
    rows — that would just recreate the "long wire over empty space" obstacle this whole
    mechanism exists to avoid). small2 review fault: a later edge's own detour lane routed
    straight through an already-placed stub's label with nothing to stop it, since neither the
    stub line nor its free-floating label was ever registered as an obstacle for anyone routed
    afterward."""
    S, T = boxes[e["from"]], boxes[e["to"]]
    sx, sy, sw, sh = S
    tx, ty, tw_, th = T
    scx, tcx = sx + sw / 2, tx + tw_ / 2
    style = e.get("style", "solid")
    label = edge_label(e)

    last_label_bbox: list[tuple[float, float, float, float] | None] = [None]

    def mk_stub(aid, bound_id, bound_box, bound_pt, free_pt, text, bound_is_start):
        last_label_bbox[0] = None
        pts = (bound_pt, free_pt) if bound_is_start else (free_pt, bound_pt)
        x0, y0 = pts[0]
        raw = [(px - x0, py - y0) for px, py in pts]
        xs, ys = [p[0] for p in raw], [p[1] for p in raw]
        minx, miny = min(xs), min(ys)
        rel = [[round(px - minx, 2), round(py - miny, 2)] for px, py in raw]
        el = b._base(aid, "arrow", x0 + minx, y0 + miny, max(xs) - minx or 1, max(ys) - miny or 1)
        bx, by, bw, bh = bound_box
        fp = [round((bound_pt[0] - bx) / bw, 4), round((bound_pt[1] - by) / bh, 4)]
        binding = {"elementId": f"box_{bound_id}", "focus": 0, "gap": ARROW_GAP, "fixedPoint": fp, "mode": "orbit"}
        el.update({
            "strokeStyle": style, "points": rel, "lastCommittedPoint": None,
            "startBinding": binding if bound_is_start else None,
            "endBinding": binding if not bound_is_start else None,
            "startArrowhead": None, "endArrowhead": "arrow",
            "elbowed": True, "fixedSegments": None, "startIsSpecial": None, "endIsSpecial": None,
        })
        b.by_id[f"box_{bound_id}"]["boundElements"].append({"id": aid, "type": "arrow"})
        if text:
            lines = text.split("\n")
            lw = text_w(text, SIZE_LABEL)
            lh = block_h(lines, SIZE_LABEL)
            cx, cy = (pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2
            if _seg_orientation(pts[0], pts[1]) == "h":
                cy -= lh / 2 + LABEL_GAP
            else:
                cx += lw / 2 + LABEL_GAP
            # Free-floating, not bound to the stub arrow — same reasoning as add_arrow above.
            b.text(f"label_{aid}", cx - lw / 2, cy - lh / 2, lines, SIZE_LABEL, align="center", w=lw)
            if label_boxes is not None:
                label_boxes.append((aid, cx - lw / 2, cy - lh / 2, lw, lh))
            last_label_bbox[0] = (cx - lw / 2, cy - lh / 2, lw, lh)
        return list(pts)

    def _reserve(pts, label_bbox):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if label_bbox:
            lx, ly, lw, lh = label_bbox
            xs += [lx, lx + lw]
            ys += [ly, ly + lh]
        return (min(xs) - 4, min(ys) - 4, max(xs) - min(xs) + 8, max(ys) - min(ys) + 8)

    out_text = (f"{label} \u2192 {_short_title(spec, e['to'])}" if label
                else f"\u2192 {_short_title(spec, e['to'])}")
    in_text = f"\u2190 from {_short_title(spec, e['from'])}"
    if direction >= 0:
        out_pts = mk_stub(f"arrow_{idx}o_{e['from']}_{e['to']}", e["from"], S,
                           (scx, sy + sh), (scx, sy + sh + STUB_LEN), out_text, True)
        reserved_out = _reserve(out_pts, last_label_bbox[0])
        in_pts = mk_stub(f"arrow_{idx}i_{e['from']}_{e['to']}", e["to"], T,
                          (tcx, ty), (tcx, ty - STUB_LEN), in_text, False)
        reserved_in = _reserve(in_pts, last_label_bbox[0])
    else:
        out_pts = mk_stub(f"arrow_{idx}o_{e['from']}_{e['to']}", e["from"], S,
                           (scx, sy), (scx, sy - STUB_LEN), out_text, True)
        reserved_out = _reserve(out_pts, last_label_bbox[0])
        in_pts = mk_stub(f"arrow_{idx}i_{e['from']}_{e['to']}", e["to"], T,
                          (tcx, ty + th), (tcx, ty + th + STUB_LEN), in_text, False)
        reserved_in = _reserve(in_pts, last_label_bbox[0])
    return out_pts, in_pts, reserved_out, reserved_in


# ---------------------------------------------------------------- main build
def build(data: dict) -> tuple[list[dict], list[str]]:
    """Returns (elements, report_lines). report_lines is the human-facing
    layout report: final size/aspect/counts, then any layout warnings —
    print it, don't just discard it; it is how a wide/crossed diagram gets caught
    before the builder ever opens the PNG."""
    global TARGET_ASPECT, STORY_NAME
    BAND_RECORDS.clear()
    WRAPS.clear()
    ROW_GUTTERS.clear()
    TARGET_ASPECT = data.get("aspect", TARGET_ASPECT)
    # Bug fix: documented ("set once per run from the spec's own `storyName`") but never actually
    # read anywhere — every spec silently got "Tejas:" regardless of its own `storyName`.
    STORY_NAME = data.get("storyName", STORY_NAME_DEFAULT)
    spec = Spec(data)
    b = Builder()
    boxes: dict[str, tuple] = {}
    note_boxes: dict[str, tuple] = {}
    header_boxes: dict[str, tuple] = {}
    if spec.sections:
        for s in spec.sections:
            measure(spec, s)
        sizes = [(s["_slot_w"], s["_slot_h"]) for s in spec.sections]
        sec_index = {s["id"]: i for i, s in enumerate(spec.sections)}

        def section_of(nid: str) -> int | None:
            if nid in sec_index:
                return sec_index[nid]
            anc = spec.ancestors(nid)
            return sec_index.get(anc[-1]) if anc else None

        sec_edges = []
        for e in spec.edges:
            ia, ib = section_of(e["from"]), section_of(e["to"])
            if ia is not None and ib is not None and ia != ib:
                sec_edges.append((min(ia, ib), max(ia, ib)))
        bands = wrap_bands(sizes, TARGET_ASPECT, SECTION_GAP, edges=sec_edges)
        y = 0.0
        for bi, band in enumerate(bands):
            if bi % 2 == 1:  # snake alternate rows — see layout_group's own version of this
                band = list(reversed(band))
            x = 0.0
            max_h = 0.0
            band_ids = []
            for si in band:
                s = spec.sections[si]
                place(spec, b, s, x, y, boxes, note_boxes, header_boxes)
                x += s["_slot_w"] + SECTION_GAP
                max_h = max(max_h, s["_slot_h"])
                band_ids.append(s["id"])
            if len(bands) > 1:
                BAND_RECORDS.append((f"{_band_label('sections')} row {bi + 1}/{len(bands)}", band_ids))
                WRAPS.append(("sections", bi, band_ids))
            y += max_h + (SECTION_GAP if bi < len(bands) - 1 else 0)
    else:
        for n in spec.top_nodes:
            measure(spec, n)
        pos, gw, gh = layout_group(spec, spec.top_nodes, data.get("layout", "flow"), nested=False, wrap=True,
                                    band_key="top")
        oy = 0.0
        if data.get("title"):
            # small1 review, visual fault #11: "Speech Recognition (iPad) - Mic Open to
            # Utterance / Ready" — a fixed 900px cap wrapped this one word short of fitting on
            # one line, so "Ready" alone became an orphan second line. The diagram itself is
            # already thousands of px wide once laid out; there's no reason the title's own
            # wrap width should be capped tighter than a typical title actually needs. Use the
            # canvas's own width (which the diagram body has already settled on by this point),
            # capped so a genuinely long title still wraps instead of over-stretching a small
            # canvas.
            lines = wrap(data["title"], SIZE_SECTION, max(900, min(gw, 1600)))
            b.text("diagram_title", (gw - text_w("\n".join(lines), SIZE_SECTION)) / 2, 0, lines, SIZE_SECTION, align="center")
            oy = block_h(lines, SIZE_SECTION) + SECTION_TITLE_GAP
            # Bug fix (small2 review, fault #1: an edge label struck through by the diagram's
            # own title): the title band (y 0..oy, full canvas width) was never registered as an
            # obstacle, so when route()'s "target to the right" branch had to detour a lane
            # *above* a blocked row (e.g. another box sitting directly between source and
            # target), nothing stopped that lane from being pushed up past y=0 into the title's
            # own text — geometry_check/border_hug never saw it either, since neither reads this
            # reserved strip. Register it like any other box so every obstacle-avoidance path,
            # and the "routed through a box" check, treats it the same as a real box.
            header_boxes["__title__"] = (0, 0, gw, oy)
        for n in spec.top_nodes:
            px, py = pos[n["id"]]
            place(spec, b, n, px, oy + py, boxes, note_boxes, header_boxes)

    # a wrapped chain's row gaps are reliably clear — give the router their real,
    # absolute y-range so a cross-row edge is routed through the gutter, not through
    # whatever happens to sit below its source box in a different column
    by_group: dict[str, list[tuple[int, list[str]]]] = {}
    for key, bi, ids in WRAPS:
        by_group.setdefault(key, []).append((bi, ids))
    for group in by_group.values():
        group.sort(key=lambda t: t[0])
        for (_, ids_a), (_, ids_b) in zip(group, group[1:]):
            bottoms = [boxes[i][1] + boxes[i][3] for i in ids_a if i in boxes]
            tops = [boxes[i][1] for i in ids_b if i in boxes]
            if bottoms and tops:
                ROW_GUTTERS.append((max(bottoms), min(tops)))

    # visual-diff.md #5/#6/#12: a chain that wraps into multiple rows (the way text wraps — see
    # wrap_bands) shouldn't connect across the row gutter with one long trunk line when that line
    # would span an empty band of more than LONG_WIRE_PX. Only the diagram's own top-level wrap
    # (plain `nodes`, band_key "top") or its `sections` row can be this long; a tiny nested box's
    # own internal row-wrap is never wide enough to matter, so this only ever fires there.
    band_of: dict[str, int] = {}
    for key, bi, ids in WRAPS:
        if key not in ("top", "sections"):
            continue
        for i in ids:
            band_of.setdefault(i, bi)

    def _lift_to_band(nid: str) -> str | None:
        while nid is not None and nid not in band_of:
            nid = spec.parent.get(nid)
        return nid

    lane_counter = [0]
    arrow_paths: list[tuple[int, dict, list]] = []
    unresolved: list[str] = []
    label_boxes: list[tuple[str, float, float, float, float]] = []
    stub_count = 0
    stubbed: set[int] = set()
    # Pass 1: convert every long cross-row edge into its stub pair *before* anything else is
    # routed, and reserve each stub's own line+label footprint as an obstacle (see
    # add_stub_pair's own docstring — small2 review: a normal edge's detour lane used to be
    # routed straight through an already-placed stub's label, since nothing marked that space as
    # occupied). Edge-declaration order no longer matters here: a stub conversion never calls
    # route() / touches lane_counter, so doing all of them first doesn't change how later,
    # normal edges get staggered onto gutter lanes relative to each other in pass 2.
    for i, e in enumerate(spec.edges):
        la, lb = _lift_to_band(e["from"]), _lift_to_band(e["to"])
        direction = None
        if la is not None and lb is not None and band_of[la] != band_of[lb]:
            direction = 1 if band_of[lb] > band_of[la] else -1
        S, T = boxes[e["from"]], boxes[e["to"]]
        straight = math.hypot((S[0] + S[2] / 2) - (T[0] + T[2] / 2), (S[1] + S[3] / 2) - (T[1] + T[3] / 2))
        if direction is not None and straight > LONG_WIRE_PX:
            out_pts, in_pts, reserved_out, reserved_in = add_stub_pair(b, i, e, spec, boxes, direction, label_boxes)
            arrow_paths.append((i, e, out_pts))
            arrow_paths.append((i, e, in_pts))
            boxes[f"__stub_{i}o__"] = reserved_out
            boxes[f"__stub_{i}i__"] = reserved_in
            stub_count += 1
            stubbed.add(i)
    # Pass 2: route every remaining edge, now with pass 1's stub reservations already present
    # in `boxes` (route()'s own obstacle list is built fresh from `boxes` on every call).
    for i, e in enumerate(spec.edges):
        if i in stubbed:
            continue
        pts, ok = route(spec, boxes, note_boxes, e, lane_counter, header_boxes)
        add_arrow(b, i, e, pts, boxes, label_boxes)
        arrow_paths.append((i, e, pts))
        if not ok:
            unresolved.append(f"arrow_{i}_{e['from']}_{e['to']}")

    report = build_report(boxes, b.elements, arrow_paths, unresolved, spec, note_boxes, label_boxes,
                           header_boxes, stub_count)
    if data.get("trees"):
        report = report + apply_tree_style(b, spec, data, boxes)
    return b.elements, report


def _loc(ref: str, boxes: dict, note_boxes: dict, arrow_paths, header_boxes: dict | None = None) -> str:
    """Approximate (x, y) canvas px for a box id, a 'note of <id>' id, or an
    'arrow_IDX_...' id — appended to a warning so a reader can go straight to the
    offending spot in a tiled render instead of bisecting tile crops by eye, or
    reading build_flow.py's own internals to find out where a warning lives
    (run5 LIMITATIONS #3, #4)."""
    if ref.startswith("arrow_"):
        idx = int(ref.split("_")[1])
        # Not a positional lookup: a wrapped-chain connector stub (see add_stub_pair) pushes two
        # arrow_paths entries that share one idx (an "out" stub and an "in" stub), so position in
        # the list no longer equals idx once any edge has been stub-converted — search by the
        # tuple's own idx field instead and average every point from every matching entry.
        allpts = [p for aidx, _e, pts in arrow_paths if aidx == idx for p in pts]
        if allpts:
            x = sum(p[0] for p in allpts) / len(allpts)
            y = sum(p[1] for p in allpts) / len(allpts)
            return f" ~({x:.0f},{y:.0f})px"
        return ""
    if ref.startswith("note of "):
        box = note_boxes.get(ref[len("note of "):])
    elif ref.startswith("header of "):
        box = (header_boxes or {}).get(ref[len("header of "):])
    else:
        box = boxes.get(ref)
    if not box:
        return ""
    x, y, w, h = box
    return f" ~({x + w / 2:.0f},{y + h / 2:.0f})px"


def build_report(boxes: dict, elements: list[dict], arrow_paths, unresolved: list[str],
                  spec: Spec, note_boxes: dict, label_boxes: list | None = None,
                  header_boxes: dict | None = None, stub_count: int = 0) -> list[str]:
    xs0 = [el["x"] for el in elements]
    ys0 = [el["y"] for el in elements]
    xs1 = [el["x"] + el["width"] for el in elements]
    ys1 = [el["y"] + el["height"] for el in elements]
    width = (max(xs1) - min(xs0)) if elements else 0
    height = (max(ys1) - min(ys0)) if elements else 0
    aspect = width / height if height else 0
    n_boxes = sum(e["type"] == "rectangle" for e in elements)
    n_arrows = sum(e["type"] == "arrow" for e in elements)
    lines = [f"layout: {width:.0f}x{height:.0f}px, aspect {aspect:.1f}:1, "
             f"{n_boxes} boxes, {n_arrows} arrows"]
    if stub_count:
        lines.append(f"wrapped-row connectors replaced with stub pairs instead of a long trunk "
                      f"line: {stub_count} (visual-diff.md #5/#6/#12)")
    main_nodes = [n for n in spec.nodes.values() if not n.get("_section")]
    with_story = sum(1 for n in main_nodes if n.get("story"))
    lines.append(f"boxes with story: {with_story} of {len(main_nodes)}")
    for hub, sat, side in BALANCED:
        lines.append(f"balanced hub: {sat} moved {side} {hub} (3+ producers on one side)")
    for mid, hub in CENTERED_FANINS:
        lines.append(f"fan-in column centred: {mid} is level with the main line, feeding {hub}")
    open_in = sum(len(n.get("_open_in_lines") or []) > 0 for n in main_nodes)
    open_out = sum(len(n.get("_open_out_lines") or []) > 0 for n in main_nodes)
    if open_in or open_out:
        lines.append(f"open ends still marked on the picture: {open_in} input, {open_out} output")

    warnings: list[str] = []
    for nid, sw, bw in WIDE_SAT_SLOTS:
        warnings.append(f"{nid}'s towers make its column {sw:.0f}px wide for a {bw:.0f}px box — that empty "
                        f"width pushes every later column right; split its towers above and below "
                        f"(automatic for 3+ plain producers), or narrow / stack the tower boxes")
    # One registry, no duplicates (SKILL.md, the tree workflow): a function already drawn
    # somewhere gets an arrow to that box, never a second box of its own — two trees growing
    # into the same function is a merge, not a copy.
    fn_boxes: dict[str, list[str]] = {}
    for nid, n in spec.nodes.items():
        for fn in n.get("functions") or []:
            fn_boxes.setdefault(str(fn), []).append(nid)
    for fn, owners in fn_boxes.items():
        if len(owners) > 1:
            warnings.append(f"same function in two boxes: {fn} is shown in {', '.join(owners)} — "
                             "one function belongs to exactly one box; delete the copy and draw an "
                             "arrow to the box that already has it (a merge).")
    # Two boxes drawn on top of each other is the one layout fault that needs no judgement at
    # all, and the satellite towers above a box are exactly where it could happen.
    tops = [(nid, bx) for nid, bx in boxes.items() if not nid.startswith("__")]
    for i in range(len(tops)):
        nid_a, (ax, ay, aw, ah) = tops[i]
        for j in range(i + 1, len(tops)):
            nid_b, (bx_, by_, bw_, bh_) = tops[j]
            if nid_a in spec.ancestors(nid_b) or nid_b in spec.ancestors(nid_a):
                continue
            ox = min(ax + aw, bx_ + bw_) - max(ax, bx_)
            oy = min(ay + ah, by_ + bh_) - max(ay, by_)
            if ox > 2 and oy > 2:
                warnings.append(f"{nid_a} and {nid_b} overlap each other by {ox:.0f}x{oy:.0f}px"
                                 f"{_loc(nid_a, boxes, note_boxes, arrow_paths)} — two boxes drawn on "
                                 "top of each other; give one of them its own column/row, or hang a "
                                 "reverse tree off a different anchor.")
    longest = max(width, height)
    if longest > WIDTH_WARN:
        warnings.append(f"{'width' if width >= height else 'height'} {longest:.0f}px > {WIDTH_WARN:.0f}px — "
                         f"render_flow.py screenshots at --scale {RENDER_SCALE_DEFAULT} by default, so this "
                         f"will auto-switch to --tiles instead of one PNG. Split the spec, reduce box count, "
                         f"or render with --scale 1 if one flat image matters more than text crispness.")
    if aspect > ASPECT_WARN:
        warnings.append(f"aspect {aspect:.1f}:1 > {ASPECT_WARN}:1 — this is a long strip, not a canvas "
                         f"(target ~{TARGET_ASPECT}:1). Fewer, deeper boxes or more rows.")
    for label, ids in BAND_RECORDS:
        rel = [boxes[i] for i in ids if i in boxes]
        if not rel:
            continue
        bx0, by0 = min(x for x, y, w, h in rel), min(y for x, y, w, h in rel)
        bx1, by1 = max(x + w for x, y, w, h in rel), max(y + h for x, y, w, h in rel)
        area = max((bx1 - bx0) * (by1 - by0), 1)
        occupied = sum(w * h for x, y, w, h in rel)
        ratio = occupied / area
        if ratio < EMPTY_WARN_RATIO:
            warnings.append(f"{label} is only {ratio * 100:.0f}% covered by its boxes "
                             f"~({(bx0 + bx1) / 2:.0f},{(by0 + by1) / 2:.0f})px — "
                             "mostly empty; merge it into a neighbouring row or move content into it.")

    # Cross-row width check: a row can be densely packed (passes EMPTY_WARN_RATIO above) and
    # still leave a blank corner if it's simply much narrower than another row in the same wrap
    # group — the canvas width is set by the widest row, so a short row's own right-hand side
    # sits empty regardless of how tightly its own boxes are packed.
    band_groups: dict[str, list[tuple[str, list[str]]]] = {}
    for (rec_label, rec_ids), (wrap_key, _, _) in zip(BAND_RECORDS, WRAPS):
        band_groups.setdefault(wrap_key, []).append((rec_label, rec_ids))
    for sibling_bands in band_groups.values():
        if len(sibling_bands) < 2:
            continue
        measured = []
        for b_label, b_ids in sibling_bands:
            rel = [boxes[i] for i in b_ids if i in boxes]
            if not rel:
                continue
            bx0, by0 = min(x for x, y, w, h in rel), min(y for x, y, w, h in rel)
            bx1, by1 = max(x + w for x, y, w, h in rel), max(y + h for x, y, w, h in rel)
            measured.append((b_label, bx1 - bx0, bx0, by0, bx1, by1))
        max_w = max((w for _, w, *_ in measured), default=0)
        if max_w <= 0:
            continue
        for b_label, w, bx0, by0, bx1, by1 in measured:
            ratio = w / max_w
            if ratio < BAND_WIDTH_RATIO_WARN:
                warnings.append(
                    f"{b_label} is only {ratio * 100:.0f}% as wide as its widest row sibling "
                    f"~({(bx0 + bx1) / 2:.0f},{(by0 + by1) / 2:.0f})px — the canvas width is set "
                    "by the widest row, so this row's own width sits empty beside it (Rule 2's "
                    "\"no corner mostly empty\" — a tightly-packed short row doesn't fix this, "
                    "only evening out row widths does: move a box across the cut, or give this "
                    "row's own content a second internal row).")

    box_hits, arrow_crossings = geometry_check(spec, boxes, note_boxes, arrow_paths, header_boxes)
    for aid, bid in box_hits:
        if bid == "header of __title__":
            warnings.append(f"{aid} is routed through the diagram's own title band"
                             f"{_loc(bid, boxes, note_boxes, arrow_paths, header_boxes)} — a lane pushed "
                             "above the top row collided with the title; reorder so the detour isn't "
                             "needed, or set \"via\" to push it further out instead of up.")
        elif bid.startswith("header of "):
            warnings.append(f"{aid} clips {bid}'s title/description text"
                             f"{_loc(bid, boxes, note_boxes, arrow_paths, header_boxes)} — an edge "
                             "leaving a nested child must still clear its own parent's heading; "
                             "reorder the children, exit a different side, or set \"via\".")
        elif bid.startswith("__stub_"):
            warnings.append(f"{aid} is routed through a connector stub's own line/label"
                             f"{_loc(bid, boxes, note_boxes, arrow_paths)} — move the stub's writer/"
                             "reader apart from this edge's own path, or set \"via\".")
        else:
            warnings.append(f"{aid} is routed through {bid}{_loc(bid, boxes, note_boxes, arrow_paths)} — "
                             "rebind the edge, reorder, or set \"via\".")
    for a1, a2 in arrow_crossings:
        warnings.append(f"{a1} crosses {a2}{_loc(a1, boxes, note_boxes, arrow_paths)} — "
                         "reorder nodes/columns, or set \"via\" on one of them.")
    for aid, nid, ov in border_hug_check(spec, boxes, arrow_paths):
        warnings.append(f"{aid} runs along {nid}'s own border for {ov:.0f}px"
                         f"{_loc(nid, boxes, note_boxes, arrow_paths)} — close enough to read as a "
                         "second outline on the box; route it further out, or set \"via\".")
    for a1, a2, gap in parallel_gap_check(arrow_paths):
        warnings.append(f"{a1} and {a2} run parallel only {gap:.0f}px apart"
                         f"{_loc(a1, boxes, note_boxes, arrow_paths)} — closer than one label's own "
                         f"height ({MIN_PARALLEL_GAP}px); stagger one onto a different lane (\"via\"), "
                         "or merge them if they share the same real-world outcome.")
    for aid in unresolved:
        warnings.append(f"{aid}{_loc(aid, boxes, note_boxes, arrow_paths)}: router could not find a "
                         "fully clear path (reported above if it still clips something) — this is a "
                         "genuine tight spot, not a silent failure.")
    for idx, e, pts in arrow_paths:
        S, T = boxes.get(e["from"]), boxes.get(e["to"])
        if not S or not T or T[0] + T[2] > S[0] + 10:
            continue  # not a loop-back (target isn't to the left of the source)
        if _v_separated(S, T):
            continue  # a forward edge that crossed a wrapped-row boundary, routed cleanly down
                       # through that row's own gutter by route()'s own "stacked" branch — not a
                       # real loop-back just because the row restarted x at 0 (see _v_separated)
        span = max(p[0] for p in pts) - min(p[0] for p in pts)
        if width and span > LONG_LOOPBACK_RATIO * width:
            warnings.append(f"arrow_{idx}_{e['from']}_{e['to']}{_loc(f'arrow_{idx}', boxes, note_boxes, arrow_paths)} "
                             f"loops back across {span / width * 100:.0f}% of the canvas width — move "
                             f"{e['to']} nearer {e['from']} (or give it its own box per writer) rather "
                             "than leaving one long return line; don't drop the edge to fix this.")

    incoming: dict[str, list[str]] = {}
    for e in spec.edges:
        incoming.setdefault(e["to"], []).append(e["from"])
    for nid in sorted(incoming):  # sorted: deterministic warning order regardless of dict/edge order
        uniq = sorted(set(incoming[nid]))
        if len(uniq) < HUB_WRITER_MIN or nid not in boxes:
            continue
        centers = [boxes[s][0] + boxes[s][2] / 2 for s in uniq if s in boxes]
        if len(centers) < HUB_WRITER_MIN or not width:
            continue
        span = max(centers) - min(centers)
        if span > HUB_SPAN_RATIO * width:
            warnings.append(
                f"{nid}{_loc(nid, boxes, note_boxes, arrow_paths)} is written to by {len(uniq)} boxes "
                f"({', '.join(uniq)}) spanning {span / width * 100:.0f}% of the canvas — a shared "
                "status/state box reached by long converging arrows is what causes routed-through and "
                "crossing warnings. Give each writer its own small near-copy of this box, right next to "
                "it, with a short tying note (e.g. \"-> same " + nid + "\"), instead of long arrows "
                "converging on one hub (see SKILL.md Target shape)."
            )

    label_boxes = label_boxes or []
    for i in range(len(label_boxes)):
        a1, ax, ay, aw, ah = label_boxes[i]
        for j in range(i + 1, len(label_boxes)):
            a2, bx, by, bw, bh = label_boxes[j]
            if ax < bx + bw + 2 and ax + aw + 2 > bx and ay < by + bh + 2 and ay + ah + 2 > by:
                warnings.append(f"label of {a1} overlaps label of {a2} ~({ax + aw / 2:.0f},{ay + ah / 2:.0f})px "
                                 "— run parallel edges further apart, merge them into one labelled edge, "
                                 "or set \"via\" on one.")
    # a label sitting on its own arrow's line is normal; a label with an unrelated
    # arrow's line drawn across it (reviewer rule #2 — "fresh -> continue" cut by
    # a "discard" line) reads just as badly as two labels overlapping each other.
    for aid, ax, ay, aw, ah in label_boxes:
        # aid's own idx token can be a bare number ("arrow_11_...") or a stub-pair's
        # "11o"/"11i" (see add_stub_pair) — strip the trailing letter before comparing,
        # so a stub's own label isn't flagged as "crossed by" its own other half.
        owner = int(re.match(r"\d+", aid.split("_")[1]).group())
        for idx, e, pts in arrow_paths:
            if idx == owner:
                continue
            if any(_hits(seg, (ax, ay, aw, ah), pad=0) for seg in zip(pts, pts[1:])):
                warnings.append(f"label of {aid} ~({ax + aw / 2:.0f},{ay + ah / 2:.0f})px is crossed by "
                                 f"arrow_{idx}_{e['from']}_{e['to']} — move the label's edge apart from "
                                 "that one, or set \"via\" on either.")

    for nid, n in spec.nodes.items():
        desc = n.get("desc") or ""
        if CODE_FIRST_RE.match(desc.lstrip()):
            warnings.append(f"{nid}: description opens with a bare call/identifier "
                             f"({CODE_FIRST_RE.match(desc.lstrip()).group()!r}) — Rule 3 wants plain "
                             "words first, the function/flag name after, in brackets.")
        title = n.get("title") or ""
        if CODE_FIRST_RE.match(title.lstrip()):
            warnings.append(f"{nid}: title opens with a bare call/identifier "
                             f"({CODE_FIRST_RE.match(title.lstrip()).group()!r}) — same Rule 3 fix as "
                             "a description: plain words first, the name after in brackets.")
        n_lines = len(n.get("_desc_lines") or [])
        if n_lines > DESC_LINE_WARN:
            hint = suggest_wrap(n.get("desc") or "", n.get("wrap", WRAP))
            fix = (f" try \"wrap\": {hint} to fit ~{DESC_LINE_WARN - 1} lines without cutting content"
                   if hint else " widening \"wrap\" won't fit this under the cap — it needs splitting")
            warnings.append(f"{nid}: description is {n_lines} lines — that's a run-on paragraph; "
                             f"split it into a child box or a short note (aim for ~6 lines);{fix}.")
        depth = n.get("_depth", 0)
        if depth > NEST_DEPTH_WARN:
            warnings.append(f"{nid}{_loc(nid, boxes, note_boxes, arrow_paths)}: nested {depth} "
                             "levels deep (parent > child > grandchild is the most a reader should "
                             "have to peel back) — flatten this into its own sibling child box "
                             "instead of nesting it further.")

    lines.append(f"layout warnings: {len(warnings)}")
    lines.extend(f"  - {w}" for w in warnings)
    return lines


# ---------------------------------------------------------------- style check
def check(elements: list[dict], tree_colors: set | None = None) -> list[str]:
    errs = []
    allowed = {INK, RED} | (tree_colors or set())
    ids = {e["id"] for e in elements if not e.get("isDeleted")}
    for el in elements:
        if el.get("isDeleted"):
            continue
        t, i = el["type"], el["id"]
        if el.get("roughness", 0) != 0:
            errs.append(f"{i}: roughness {el['roughness']} (must be 0 — no sloppiness)")
        if el.get("strokeColor") not in allowed:
            errs.append(f"{i}: strokeColor {el.get('strokeColor')} (only {INK}, {RED} for review notes, "
                        f"or a tree colour when the spec defines \"trees\")")
        if el.get("backgroundColor") not in ("transparent", None):
            errs.append(f"{i}: has a fill {el.get('backgroundColor')} (boxes are unfilled)")
        if t == "text" and el.get("fontFamily") != FONT:
            errs.append(f"{i}: fontFamily {el.get('fontFamily')} (must be 6 = Nunito)")
        if t == "rectangle":
            if (el.get("roundness") or {}).get("type") != 3:
                errs.append(f"{i}: rectangle without rounded corners")
            if el.get("strokeWidth") not in (1, 2):
                errs.append(f"{i}: strokeWidth {el.get('strokeWidth')} (must be 2 for a depth-0/"
                             "section box, or 1 for a nested box/story strip — no other weight)")
        if t == "arrow":
            if not el.get("elbowed"):
                errs.append(f"{i}: arrow is not an elbow arrow")
            if el.get("startArrowhead") is not None or el.get("endArrowhead") != "arrow":
                errs.append(f"{i}: arrowheads must be start=None, end='arrow'")
            # A connector stub (add_stub_pair's "o"/"i" half of a wrapped-row pair, id
            # "arrow_<N>o_..."/"arrow_<N>i_...") is deliberately bound at only one end — the
            # other end is a free point hanging in the row's own gutter, standing in for the
            # rest of a long trunk line a reader would otherwise have to track across empty
            # canvas (visual-diff.md #5). An ordinary arrow still needs both ends bound.
            # An open end's red marker (place_open_marks) is deliberately bound at one end only:
            # the other end is the hole in the picture — the input whose source nobody has traced
            # yet. That is the whole point of the marker, so it isn't a missing binding.
            if i.startswith("openend_in_"):
                required = ("endBinding",)
            elif i.startswith("openend_out_"):
                required = ("startBinding",)
            else:
                m = re.search(r"_\d+([oi])_", i)
                required = ("startBinding",) if m and m.group(1) == "o" else \
                           ("endBinding",) if m and m.group(1) == "i" else ("startBinding", "endBinding")
            for k in required:
                bd = el.get(k)
                if not bd or bd.get("elementId") not in ids:
                    errs.append(f"{i}: {k} missing — arrows must be attached to boxes at both ends")
        if t in ("ellipse", "diamond"):
            errs.append(f"{i}: {t} used — decisions are rectangles titled as a question")
    return errs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?", help="flow spec JSON")
    ap.add_argument("-o", "--out", help="output .excalidraw path (default: next to spec)")
    ap.add_argument("--copy", action="store_true", help="also copy elements to the macOS clipboard for pasting")
    ap.add_argument("--check", metavar="FILE", help="only check an existing .excalidraw file against the style rules")
    ap.add_argument("--target-aspect", type=float, default=TARGET_ASPECT_DEFAULT,
                     help=f"width:height to wrap long chains toward (default {TARGET_ASPECT_DEFAULT}); "
                          "a spec's own top-level \"aspect\" field overrides this")
    args = ap.parse_args()

    if args.check:
        data = json.loads(Path(args.check).read_text())
        errs = check(data.get("elements", []))
        print("\n".join(errs) if errs else "OK — follows the style rules")
        sys.exit(1 if errs else 0)
    if not args.spec:
        ap.error("spec is required")

    global TARGET_ASPECT
    TARGET_ASPECT = args.target_aspect

    spec_path = Path(args.spec)
    data = json.loads(spec_path.read_text())
    elements, report = build(data)
    tcols = ({tr.get("color") or TREE_COLORS[i % len(TREE_COLORS)] for i, tr in enumerate(data["trees"])}
             if data.get("trees") else set())
    errs = check(elements, tcols)
    if errs:
        print("internal style check failed:\n" + "\n".join(errs), file=sys.stderr)
        sys.exit(2)
    out = Path(args.out) if args.out else spec_path.with_name(spec_path.name.replace(".flow.json", "").replace(".json", "") + ".excalidraw")
    doc = {
        "type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
        "elements": elements,
        "appState": {"gridSize": 20, "viewBackgroundColor": "#ffffff", "currentItemFontFamily": FONT,
                     "currentItemRoughness": 0, "currentItemArrowType": "elbow"},
        "files": {},
    }
    out.write_text(json.dumps(doc, indent=1))
    print(f"wrote {out}  ({sum(e['type']=='rectangle' for e in elements)} boxes, "
          f"{sum(e['type']=='arrow' for e in elements)} arrows)")
    print("\n".join(report))
    if args.copy:
        clip = json.dumps({"type": "excalidraw/clipboard", "elements": elements, "files": {}})
        subprocess.run(["pbcopy"], input=clip.encode(), check=True)
        print("copied to clipboard — click on the Excalidraw canvas and press Cmd+V")


if __name__ == "__main__":
    main()
