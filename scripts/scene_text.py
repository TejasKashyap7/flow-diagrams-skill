#!/usr/bin/env python3
"""Dump all text of an Excalidraw scene (e.g. a hand-drawn reference diagram) grouped by region.

A hand-made diagram is the ground truth for depth: every text block in it must be accounted for
(kept, moved, replaced, removed) in the new diagram. This prints them in reading order with
position, size and colour (red = review note), so nothing is overlooked.

Usage:
    python3 scene_text.py scene.excalidraw|scene.json [--bbox x1,y1,x2,y2] [--cell 700] [--md out.md]

--bbox   only texts whose top-left is inside this rectangle (scene coordinates)
--cell   spatial grouping size in px (texts in the same cell are listed together, top-to-bottom)
--list-regions   print a coarse density map first, to find where the sections are
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scene")
    ap.add_argument("--bbox")
    ap.add_argument("--cell", type=int, default=700)
    ap.add_argument("--md", help="also write the dump to this markdown file")
    ap.add_argument("--list-regions", action="store_true")
    ap.add_argument("--stats", action="store_true", help="only print structure numbers (boxes, arrows, arrow lengths, characters, size) for --bbox; use them as the size budget")
    args = ap.parse_args()
    data = json.loads(Path(args.scene).read_text())
    els = data if isinstance(data, list) else data.get("elements", [])
    live = [e for e in els if not e.get("isDeleted")]
    texts = [e for e in live if e["type"] == "text" and (e.get("text") or "").strip()]
    if args.bbox:
        x1, y1, x2, y2 = (float(v) for v in args.bbox.split(","))
        texts = [t for t in texts if x1 <= t["x"] <= x2 and y1 <= t["y"] <= y2]
    arrows = [e for e in live if e["type"] == "arrow"]
    if args.stats:
        import math
        import statistics
        if args.bbox:
            def centre(e):
                return e["x"] + e.get("width", 0) / 2, e["y"] + e.get("height", 0) / 2
            inb = lambda e: x1 <= centre(e)[0] <= x2 and y1 <= centre(e)[1] <= y2
            arrows = [a for a in arrows if inb(a)]
            rects = [e for e in live if e["type"] == "rectangle" and inb(e)]
        else:
            rects = [e for e in live if e["type"] == "rectangle"]
        L = sorted(sum(math.hypot(a["points"][i + 1][0] - a["points"][i][0], a["points"][i + 1][1] - a["points"][i][1])
                       for i in range(len(a["points"]) - 1)) for a in arrows)
        print(f"boxes (rectangles, incl. frames and nested): {len(rects)}; arrows: {len(arrows)}; text blocks: {len(texts)}; "
              f"characters: {sum(len(t['text']) for t in texts)}; red notes: {sum(1 for t in texts if t.get('strokeColor') == '#e03131')}")
        if L:
            print(f"arrow length px: median {statistics.median(L):.0f}, 90th pct {L[int(.9 * (len(L) - 1))]:.0f}, max {L[-1]:.0f}; "
                  f"arrows over 1500 px: {sum(1 for v in L if v > 1500)}")
        if rects:
            print(f"extent: {max(r['x'] + r['width'] for r in rects) - min(r['x'] for r in rects):.0f} x "
                  f"{max(r['y'] + r['height'] for r in rects) - min(r['y'] for r in rects):.0f} px")
        return
    by_id = {e["id"]: e for e in live}
    print(f"{len(live)} elements, {len(texts)} text blocks, {len(arrows)} arrows"
          f" ({sum(1 for t in texts if t.get('strokeColor') == '#e03131')} red)")
    if args.list_regions:
        cnt = Counter((int(t["x"] // args.cell), int(t["y"] // args.cell)) for t in texts)
        for (cx, cy), n in sorted(cnt.items()):
            print(f"  cell x[{cx * args.cell},{(cx + 1) * args.cell}) y[{cy * args.cell},{(cy + 1) * args.cell}): {n} texts")
    out: list[str] = []
    cells: dict[tuple[int, int], list] = {}
    for t in texts:
        cells.setdefault((int(t["x"] // args.cell), int(t["y"] // args.cell)), []).append(t)
    for key in sorted(cells):
        out.append(f"\n===== region x~{key[0] * args.cell} y~{key[1] * args.cell} =====")
        for t in sorted(cells[key], key=lambda e: (round(e["y"] / 40), e["x"])):
            tag = []
            if t.get("strokeColor") == "#e03131":
                tag.append("RED NOTE")
            c = by_id.get(t.get("containerId") or "")
            if c is not None:
                tag.append("ARROW LABEL" if c["type"] == "arrow" else "in-box text")
            tag.append(f"fs{round(t.get('fontSize', 0))}")
            body = t["text"].strip()
            out.append(f"[{int(t['x'])},{int(t['y'])}] ({', '.join(tag)})\n{body}\n")
    text = "\n".join(out)
    print(text)
    if args.md:
        Path(args.md).write_text(text)


if __name__ == "__main__":
    main()
