#!/usr/bin/env python3
"""Build an Excalidraw flow diagram in the house style from a small JSON spec.

Usage:
    python3 build_flow.py spec.json -o out.excalidraw [--copy] [--coverage inventory.md]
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
SIZE_SECTION = 70
SIZE_TITLE = 20
SIZE_CHILD_TITLE = 16
SIZE_BODY = 16
SIZE_LABEL = 16

PAD = 24  # inner padding of a box
HEAD_GAP = 12  # heading -> description
CHILD_GAP = 28  # header -> nested children block
SECTION_PAD = 70
SECTION_TITLE_GAP = 50
WRAP = 420  # description wrap width (px): width of one text column in a box
MAX_COLS = 3  # a leaf box body may run in up to this many text columns
BOX_ASPECT = 1.3  # target width : height of a leaf box (text columns and width are chosen to get near it)
MAX_BOX_W = 1500
CODE_MAX = 720  # code-ish lines may grow the box up to this before wrapping
MIN_W = 180
COL_GAP_MIN = 150
ROW_GAP = 60
NESTED_ROW_GAP = 24
SECTION_GAP = 260
ARROW_GAP = 4  # distance between arrow tip and box edge
NOW = int(time.time() * 1000)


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


def wrap(text: str, size: float, maxw: float, code_max: float | None = None) -> list[str]:
    out: list[str] = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        limit = (CODE_MAX if code_max is None else code_max) if is_code(line) else maxw
        if text_w(line, size) <= limit:
            out.append(line)
            continue
        indent = line[: len(line) - len(line.lstrip())]
        cur = indent
        for word in line.split():
            trial = (cur + " " + word) if cur.strip() else indent + word
            if text_w(trial, size) <= max(limit, maxw) or not cur.strip():
                cur = trial
            else:
                out.append(cur)
                cur = indent + word
        out.append(cur)
    return out


def block_h(lines: list[str], size: float) -> float:
    return len(lines) * size * LH if lines else 0


# ---------------------------------------------------------------- element factory
class Builder:
    def __init__(self) -> None:
        self.elements: list[dict] = []
        self.by_id: dict[str, dict] = {}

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
        return el

    def rect(self, eid, x, y, w, h, dashed=False) -> dict:
        el = self._base(eid, "rectangle", x, y, w, h)
        el["roundness"] = {"type": 3}
        el["strokeStyle"] = "dashed" if dashed else "solid"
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


# ---------------------------------------------------------------- body composition
def _as_list(v) -> list:
    return v if isinstance(v, list) else ([] if v in (None, "") else [v])


def is_na(v) -> bool:
    """True for an explicit "n/a" (also "n/a: plumbing box"): the author looked and there is nothing to say.
    Nothing is drawn for it and the depth hints treat the field as answered."""
    first = (v[0] if isinstance(v, list) and v else v)
    return isinstance(first, str) and first.strip().lower().startswith(("n/a", "na:", "none:")) and len(first) < 90


def compose_blocks(n: dict, extra: list[str] | None = None) -> list[str]:
    """desc, state, code, example, why, exits (+ ledger rows / flag duties) as separate text blocks (paragraphs).
    Blocks stay whole when the box body is laid out in columns."""
    parts: list[str] = []
    if n.get("desc"):
        parts.append(n["desc"])
    for key, lead in (("state", "State: "), ("code", ""), ("example", "Example: "), ("why", "Why: ")):
        v = n.get(key)
        if not v or is_na(v):
            continue
        items = v if isinstance(v, list) else [v]
        if key == "code":
            parts.append("\n".join(("  " + ln) if ln.strip() else "" for ln in "\n".join(items).split("\n")))
        else:
            first = items[0]
            # never double the prefix: "Why? ..." / "Why: ..." / "Example 1 ..." already carry their own lead
            if lead and first.lstrip().lower().startswith(lead.split(":")[0].lower()):
                lead = ""
            parts.append("\n".join(lead + it if i == 0 else it for i, it in enumerate(items)))
    exits = _as_list(n.get("exits"))
    if exits and not is_na(exits):  # terminal outcomes written inside the box instead of extra boxes + arrows
        lines = []
        for x in exits:
            if isinstance(x, dict):
                lines.append(f"\u2192 {x.get('when', x.get('label', ''))}: {x.get('then', x.get('text', ''))}")
            else:
                lines.append(f"\u2192 {x}")
        parts.append("Exits (no further box):\n" + "\n".join(lines))
    parts.extend(extra or [])
    return parts


def compose_body(n: dict, extra: list[str] | None = None) -> str:
    return "\n\n".join(compose_blocks(n, extra))


# ---------------------------------------------------------------- spec walking
def _find_list(data: dict, nid: str):
    """The list (section nodes / children / top-level nodes) that holds node `nid`, or None."""
    def walk(lst):
        for n in lst:
            if n.get("id") == nid:
                return lst
            r = walk(n.get("children") or [])
            if r is not None:
                return r
        return None
    for sec in data.get("sections") or []:
        r = walk(sec.get("nodes") or [])
        if r is not None:
            return r
    return walk(data.get("nodes") or [])


def _find_node(data: dict, nid: str):
    lst = _find_list(data, nid)
    return next((n for n in lst if n.get("id") == nid), None) if lst is not None else None


def expand_stubs(data: dict) -> list[dict]:
    """Edges with `"stub": true` (or a tag string) become two short arrows through small named connector
    pills: `source -> [-> to Target (A)]` next to the source and `[(A) from Source ->] -> target` next to
    the target. A far-apart link (a flag write, a hand-over, a feedback path) then costs two 100 px arrows
    instead of one 5000 px line. Returns the original edge list (before expansion) for linting."""
    orig = [dict(e) for e in data.get("edges") or []]
    out, tags = [], iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    for k, e in enumerate(data.get("edges") or []):
        if not e.get("stub"):
            out.append(e)
            continue
        a, z = _find_node(data, e["from"]), _find_node(data, e["to"])
        la, lz = _find_list(data, e["from"]), _find_list(data, e["to"])
        if a is None or z is None:
            sys.exit(f"spec: stub edge {e['from']} -> {e['to']} refers to an unknown id")
        tag = e["stub"] if isinstance(e["stub"], str) else next(tags, f"S{k}")
        oid, iid = f"stub{k}_out", f"stub{k}_in"
        lab = e.get("label")
        # in a stack ("column"/"grid") the order is the spec order, so the pills go right next to their box
        la.insert(la.index(a) + 1, {"id": oid, "title": f"\u2192 [{tag}] {z.get('title', z['id'])}", "dashed": True, "stub": True, "wrap": 260})
        lz.insert(lz.index(z), {"id": iid, "title": f"[{tag}] from {a.get('title', a['id'])} \u2192", "dashed": True, "stub": True, "wrap": 260})
        base = {k2: v for k2, v in e.items() if k2 not in ("from", "to", "stub")}   # `accept` stays on both halves
        out.append({**base, "from": e["from"], "to": oid})
        out.append({**base, "from": iid, "to": e["to"]})
    data["edges"] = out
    return orig


def _wrap_label(lab: str, width: float = 230) -> str:
    if "\n" in lab or text_w(lab, SIZE_LABEL) <= width:
        return lab
    return "\n".join(wrap(lab, SIZE_LABEL, width))


class Spec:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.sections: list[dict] = data.get("sections") or []
        self.top_nodes: list[dict] = data.get("nodes") or []
        if self.sections and self.top_nodes:
            sys.exit("spec: use either 'sections' or top-level 'nodes', not both")
        self.layout_notes: list[str] = []
        self.orig_edges: list[dict] = expand_stubs(data)
        self.edges: list[dict] = data.get("edges") or []
        for e in self.edges:  # long labels wrap on their own
            if e.get("label"):
                e["label"] = _wrap_label(e["label"], float(data.get("labelWidth", 230)))
        # sibling labels: edges leaving (or entering) the same box get staggered label positions, so they do not pile up
        for key in ("from", "to"):
            groups: dict[str, list[dict]] = {}
            for e in self.edges:
                if e.get("label") and "labelAt" not in e:
                    groups.setdefault(e[key], []).append(e)
            for g in groups.values():
                if len(g) > 1:
                    for j, e in enumerate(g):
                        e["labelAt"] = (0.12 + 0.2 * j) if key == "from" else (0.88 - 0.2 * j)
                        e["_autoLabelAt"] = True
        self.notes: dict[str, str] = {}
        for n in data.get("notes") or []:
            self.notes[n["for"]] = (self.notes.get(n["for"], "") + "\n" + n["text"]).strip()
        self.nodes: dict[str, dict] = {}
        self.parent: dict[str, str | None] = {}
        self.dups: list[str] = []
        for s in self.sections:
            s["_section"] = True
            self._index(s, None, -1)
            for n in s.get("nodes") or []:
                self._index(n, s["id"], 0)
        for n in self.top_nodes:
            self._index(n, None, 0)
        if self.dups:
            sys.exit("spec: duplicate ids (section ids and box ids share ONE namespace, and edges use box ids): "
                     + "; ".join(self.dups) + ". Rename one of each pair, e.g. prefix sections with `sec_`.")
        for i, e in enumerate(self.edges):
            for k in ("from", "to"):
                if e[k] not in self.nodes:
                    sys.exit(f"spec: edge #{i} {e} refers to unknown id '{e[k]}'")
            if e["to"] in self.ancestors(e["from"]) or e["from"] in self.ancestors(e["to"]):
                sys.exit(f"spec: edge {e['from']} -> {e['to']} connects a box to its own container; "
                         "nested boxes are connected by being inside, not by arrows")
            if e.get("style", "solid") not in ("solid", "dotted", "dashed"):
                sys.exit(f"spec: edge style must be solid|dotted|dashed, got {e.get('style')}")
        self._ledgers()

    def _ledgers(self) -> None:
        """Boxes with `ledger` rows (flag, meaning, sets/resets/reads: [box ids or {by, when}]) list the lifecycle of
        every flag in ONE place with no arrows; every box named in a row gets a one-line `Flags:` note in its body."""
        duties: dict[str, list[str]] = {}
        named: set[str] = set()   # boxes named in any ledger row, also under `reads` only
        for lid, n in list(self.nodes.items()):
            rows = n.get("ledger")
            if not rows:
                continue
            lines = []
            for r in rows:
                head = r["flag"] + (f": {r['meaning']}" if r.get("meaning") else "")
                if r.get("init") is not None:
                    head += f" (starts {r['init']})"
                block = [head]
                for verb, key in (("set by", "sets"), ("reset by", "resets"), ("read by", "reads")):
                    parts = []
                    for it in _as_list(r.get(key)):
                        by, when = (it.get("by"), it.get("when", "")) if isinstance(it, dict) else (it, "")
                        if by not in self.nodes:
                            sys.exit(f"spec: ledger '{lid}' row '{r['flag']}' names unknown box '{by}' in `{key}`")
                        parts.append(self.nodes[by].get("title", by) + (f" ({when})" if when else ""))
                        named.add(by)
                        if key != "reads":
                            duties.setdefault(by, []).append(f"{verb[:-3]}s {r['flag']}" + (f" ({when})" if when else ""))
                    if parts:
                        block.append(f"{verb}: " + "; ".join(parts))
                lines.append("\n".join(block))
            n["_ledger_text"] = "\n\n".join(lines)
            n["_ledger_blocks"] = lines   # one block per flag, so the ledger can run in columns
            n["_ledger_for"] = lid
        for nid, n in self.nodes.items():
            extra = []
            if n.get("_ledger_blocks"):
                extra.extend(n["_ledger_blocks"])
            if duties.get(nid) or nid in named:
                n["_flag_duties"] = duties.get(nid, [])
            if duties.get(nid) and self.data.get("flagNotes"):   # opt-in: the ledger already lists this, so by default the box is not repeated
                extra.append("Flags: " + "; ".join(dict.fromkeys(duties[nid])) + ". (full lifecycle in the flag ledger)")
            if extra:
                base = {**n, "desc": n["_raw"]["desc"]}
                n["_blocks"] = compose_blocks(base, extra)
                n["desc"] = "\n\n".join(n["_blocks"])

    def _index(self, n: dict, parent: str | None, depth: int) -> None:
        if "id" not in n:
            sys.exit(f"spec: every box needs an 'id': {n}")
        if n["id"] in self.nodes:
            kind = lambda m: "section" if m.get("_section") else "box"
            self.dups.append(f"'{n['id']}' is used by a {kind(self.nodes[n['id']])} and by a {kind(n)}")
            return
        n["_depth"] = depth
        n["_raw"] = {k: n.get(k) for k in ("desc", "state", "code", "example", "why", "exits")}
        n["_blocks"] = compose_blocks(n)          # before `desc` is replaced by the composed body
        n["desc"] = "\n\n".join(n["_blocks"])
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


COL_TEXT_GAP = 44  # gap between two text columns inside one box


def _partition(heights: list[float], k: int) -> list[list[int]]:
    """Split blocks (in order) into k contiguous groups with the smallest tallest group (exact DP, blocks are few)."""
    n = len(heights)
    pre = [0.0]
    for h in heights:
        pre.append(pre[-1] + h)
    INF = float("inf")
    best = [[INF] * (k + 1) for _ in range(n + 1)]
    cut = [[0] * (k + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for j in range(1, k + 1):
        for i in range(j, n + 1):
            for m in range(j - 1, i):
                v = max(best[m][j - 1], pre[i] - pre[m] + LH * SIZE_BODY * (i - m - 1))
                if v < best[i][j] - 1e-9:
                    best[i][j], cut[i][j] = v, m
    out, i = [], n
    for j in range(k, 0, -1):
        m = cut[i][j]
        out.append(list(range(m, i)))
        i = m
    return out[::-1]


def shape_leaf(spec: "Spec", n: dict, tsize: float, pad: float) -> None:
    """Choose how the body text of a leaf box is laid out: 1..MAX_COLS text columns, each `wrap` px wide (default WRAP),
    so that the box comes out near the target aspect (`aspect` on the box, `boxAspect` on the spec, default 1.3) instead of
    a tall strip. Blocks (desc / state / code / example / why / exits / one ledger row) stay whole inside a column.
    `columns` on the box forces the count. Deterministic: same text, same layout."""
    blocks = [b for b in n.get("_blocks", []) if b.strip()]
    tl = n["_title_lines"]
    title_w, th = text_w("\n".join(tl), tsize), block_h(tl, tsize)
    if not blocks:
        n["_cols"], n["_colw"] = [], []
        n["_head_h"] = th
        return
    import math
    target = float(n.get("aspect", spec.data.get("boxAspect", BOX_ASPECT)))
    kmax = int(spec.data.get("maxColumns", MAX_COLS))
    colw = float(n.get("wrap", WRAP))
    ks = [int(n["columns"])] if n.get("columns") else list(range(1, kmax + 1))
    best = None
    for k in ks:
        if k > len(blocks):
            continue
        code_max = CODE_MAX if k == 1 else min(CODE_MAX, max(colw * 1.25, 520))
        wrapped = [wrap(b, SIZE_BODY, colw, code_max) for b in blocks]
        groups = _partition([block_h(w_, SIZE_BODY) for w_ in wrapped], k)
        cols, widths = [], []
        for g in groups:
            lines: list[str] = []
            for bi in g:
                if lines:
                    lines.append("")
                lines.extend(wrapped[bi])
            cols.append(lines)
            widths.append(max((text_w(ln, SIZE_BODY) for ln in lines), default=0))
        bodyw = sum(widths) + COL_TEXT_GAP * (len(cols) - 1)
        bodyh = max(block_h(c, SIZE_BODY) for c in cols)
        W = max(title_w, bodyw) + 2 * pad
        H = pad + th + HEAD_GAP + bodyh + pad
        sc = abs(math.log(W / H / target)) + 0.06 * (k - 1) + (3 * (W - MAX_BOX_W) / MAX_BOX_W if W > MAX_BOX_W else 0)
        if best is None or sc < best[0] - 1e-9:
            best = (sc, cols, widths, bodyh)
    if best is None:  # `columns` larger than the number of blocks
        return shape_leaf(spec, {**n, "columns": 0}, tsize, pad)
    _, cols, widths, bodyh = best
    n["_cols"], n["_colw"] = cols, widths
    n["_desc_lines"] = [ln for c in cols for ln in c]
    n["_head_h"] = th + HEAD_GAP + bodyh


# ---------------------------------------------------------------- measuring
def measure(spec: Spec, n: dict) -> None:
    section = n.get("_section", False)
    if section:
        tsize, pad = SIZE_SECTION, SECTION_PAD
    else:
        tsize, pad = (SIZE_TITLE if n["_depth"] == 0 else SIZE_CHILD_TITLE), PAD
    wrapw = n.get("wrap", WRAP)
    n["_title_lines"] = wrap(n.get("title", ""), tsize, max(wrapw, 360 if section else wrapw))
    n["_desc_lines"] = wrap(n.get("desc", ""), SIZE_BODY, wrapw) if n.get("desc") else []
    n["_tsize"], n["_pad"] = tsize, pad
    head_w = max(text_w("\n".join(n["_title_lines"]), tsize), text_w("\n".join(n["_desc_lines"]), SIZE_BODY))
    head_h = block_h(n["_title_lines"], tsize)
    if n["_desc_lines"]:
        head_h += HEAD_GAP + block_h(n["_desc_lines"], SIZE_BODY)
    n["_head_h"] = head_h

    kids = spec.kids(n)
    if kids:
        for k in kids:
            measure(spec, k)
        mode = n.get("layout") or (spec.data.get("sectionLayout", "flow") if section else "auto")
        fold = n.get("fold", True) and mode not in ("row", "rows")
        if "fold" not in n and any("rank" in k for k in kids) and mode == "flow":
            # a hand-set column (`rank`) means the author is in charge of the columns: no automatic folding of them
            fold = False
            spec.layout_notes.append(f"'{n['id']}': `rank` is set on a box, so this group is not folded automatically "
                                     "(`aspect`/`maxWidth` have no effect on it; use `layout: \"rows\"` to get an aspect-driven layout)")
        if section:
            aspect = float(n.get("aspect", spec.data.get("sectionAspect", 1.5)))
            maxw_ = float(n.get("maxWidth", spec.data.get("sectionMaxWidth", 7500 if mode == "rows" else 3400)))
        else:
            aspect = float(n.get("aspect", 1.3))
            maxw_ = float(n.get("maxWidth", 2400 if mode == "rows" else 1900))
        pos, gw, gh = layout_group(spec, kids, mode, nested=not section, fold=fold, aspect=aspect,
                                   maxw=maxw_, cols=n.get("cols"), per_row=n.get("perRow"), snake=bool(n.get("snake", True)),
                                   order_flow=(n.get("order") == "flow"))
        n["_group"] = (pos, gw, gh)
        if n.get("desc") and "wrap" not in n and gw > wrapw:  # use the parent's full width
            n["_desc_lines"] = wrap(n["desc"], SIZE_BODY, gw)
            head_w = max(text_w("\n".join(n["_title_lines"]), tsize), text_w("\n".join(n["_desc_lines"]), SIZE_BODY))
            head_h = block_h(n["_title_lines"], tsize) + HEAD_GAP + block_h(n["_desc_lines"], SIZE_BODY)
            n["_head_h"] = head_h
        if section:  # wrap the big title to the width of the content, not a fixed 360 px
            n["_title_lines"] = wrap(n.get("title", ""), tsize, max(gw, 360))
            head_w = text_w("\n".join(n["_title_lines"]), tsize)
            n["_head_h"] = head_h = block_h(n["_title_lines"], tsize)
        gap = SECTION_TITLE_GAP if section else CHILD_GAP
        w = max(head_w, gw) + 2 * pad
        h = pad + head_h + gap + gh + pad
    else:
        shape_leaf(spec, n, tsize, pad)
        if n.get("_cols"):
            head_w = max(text_w("\n".join(n["_title_lines"]), tsize), sum(n["_colw"]) + COL_TEXT_GAP * (len(n["_cols"]) - 1))
        else:
            head_w = text_w("\n".join(n["_title_lines"]), tsize)
        w = head_w + 2 * pad
        h = pad + n["_head_h"] + pad
    n["_w"] = max(w, MIN_W, n.get("width", 0))
    n["_h"] = max(h, n.get("height", 0))

    note = spec.notes.get(n["id"])
    n["_note_lines"] = wrap(note, SIZE_BODY, max(240, min(n["_w"], n["_w"] * 0.7 if n["_w"] > 400 else n["_w"]))) if note else []
    n["_note_h"] = block_h(n["_note_lines"], SIZE_BODY) + 8 if note else 0
    n["_slot_w"] = max(n["_w"], text_w("\n".join(n["_note_lines"]), SIZE_BODY)) if note else n["_w"]
    n["_slot_h"] = n["_h"] + n["_note_h"]


def _fold_score(W: float, H: float, aspect: float, maxw: float) -> float:
    import math
    s = abs(math.log(max(W, 1) / max(H, 1) / aspect))
    if W > maxw:
        s += 2 + 3 * (W - maxw) / maxw
    return s


def layout_rows(spec: Spec, items: list[dict], nested: bool, aspect: float, maxw: float,
                per_row=None, snake: bool = True, order_flow: bool = False):
    """`layout: "rows"`: the boxes in spec order, left to right, wrapped into rows like text (the way the hand-made
    reference is laid out). Predictable: the order is the spec order, `perRow` (a number or a list such as [3,4,4])
    fixes the rows, otherwise the row width is chosen so the group comes out near `aspect` (width : height) and not wider
    than `maxWidth`. A wider limit never gives more rows. `snake` (default) runs every second row right to left so the
    arrow that leaves a row is short and drops straight down; `snake: false` keeps every row left to right."""
    if order_flow and len(items) > 2:   # `order: "flow"`: depth-first along the arrows, so linked boxes sit next to each other
        byid = {n["id"]: n for n in items}
        top = set(byid)

        def lift0(x):
            while x is not None and x not in top:
                x = spec.parent.get(x)
            return x
        succ: dict[str, list[str]] = {i: [] for i in byid}
        indeg = {i: 0 for i in byid}
        for e in spec.orig_edges:
            a, b = lift0(e["from"]), lift0(e["to"])
            if a and b and a != b and b not in succ[a]:
                succ[a].append(b); indeg[b] += 1
        seen, out_ = set(), []

        def visit(u):
            seen.add(u); out_.append(u)
            for v in succ[u]:
                if v not in seen:
                    visit(v)
        for i in byid:                      # roots first (no incoming arrow), then whatever is left, always in spec order
            if indeg[i] == 0 and i not in seen:
                visit(i)
        for i in byid:
            if i not in seen:
                visit(i)
        items = [byid[i] for i in out_]
    ids = [n["id"] for n in items]
    pos_of = {i: k for k, i in enumerate(ids)}
    gap = [COL_GAP_MIN] * max(len(items) - 1, 0)
    lift_ids = set(ids)

    def lift(x):
        while x is not None and x not in lift_ids:
            x = spec.parent.get(x)
        return x
    for e in spec.edges:
        a, b = lift(e["from"]), lift(e["to"])
        if a and b and abs(pos_of[a] - pos_of[b]) == 1 and e.get("label"):
            k = min(pos_of[a], pos_of[b])
            gap[k] = max(gap[k], text_w(e["label"], SIZE_LABEL) + 140)
    if nested:
        gap = [min(g, 120) for g in gap]
    widths = [n["_slot_w"] for n in items]
    heights = [n["_slot_h"] for n in items]
    row_gap = (60 if nested else ROW_GAP + 110)

    def shelf(limit: float) -> list[list[int]]:
        rows_, cur, x = [], [], 0.0
        for i in range(len(items)):
            add = widths[i] + (gap[i - 1] if cur else 0)
            if cur and x + add > limit:
                rows_.append(cur); cur, x = [], 0.0
                add = widths[i]
            cur.append(i); x += add
        if cur:
            rows_.append(cur)
        return rows_

    def size(rows_):
        rw = [sum(widths[i] for i in r) + sum(gap[i] for i in r[:-1]) for r in rows_]
        rh = [max(heights[i] for i in r) for r in rows_]
        return rw, rh, max(rw), sum(rh) + row_gap * (len(rows_) - 1)

    if per_row:
        counts = [int(per_row)] * len(items) if not isinstance(per_row, list) else [int(c) for c in per_row]
        rows_, k = [], 0
        for c in counts:
            if k >= len(items):
                break
            rows_.append(list(range(k, min(k + c, len(items))))); k += c
        if k < len(items):
            rows_.append(list(range(k, len(items))))
    else:
        cands = set()
        for i in range(len(items)):
            acc = 0.0
            for j in range(i, len(items)):
                acc += widths[j] + (gap[j - 1] if j > i else 0)
                cands.add(round(acc, 1))
        best = None
        for lim in sorted(cands):
            if lim < max(widths):
                continue
            rows_c = shelf(lim)
            _, _, W, H = size(rows_c)
            sc = _fold_score(W, H, aspect, maxw)
            if best is None or sc < best[0] - 1e-9:
                best = (sc, rows_c)
        rows_ = best[1] if best else [list(range(len(items)))]
    rw, rh, gw, gh = size(rows_)
    pos: dict[str, tuple[float, float]] = {}
    y = 0.0
    for ri, r in enumerate(rows_):
        order_ = list(reversed(r)) if (snake and ri % 2) else list(r)   # visual left-to-right order
        x = (gw - rw[ri]) if (snake and ri % 2) else 0.0               # snake rows hug the right edge
        for i in order_:
            pos[ids[i]] = (x, y + (rh[ri] - heights[i]) / 2)
            nxt = i - 1 if (snake and ri % 2) else i
            x += widths[i] + (gap[nxt] if (nxt >= 0 and nxt < len(gap)) else COL_GAP_MIN)
        y += rh[ri] + row_gap
    return pos, gw, gh


def layout_group(spec: Spec, items: list[dict], mode: str, nested: bool, fold: bool = True,
                 aspect: float = 1.5, maxw: float = 3400, cols: int | None = None, per_row=None, snake: bool = True, order_flow: bool = False):
    """Lay out sibling boxes left-to-right in layered columns. Returns (positions, w, h).

    Auto-fold: when the layered result would be too wide (or, for `column`/`grid` groups, too tall)
    for the target `aspect` (width / height) and `maxw`, the columns are wrapped into bands stacked
    vertically (or a stack is split into side-by-side stacks), so the group comes out roughly
    `aspect` : 1 instead of one long strip or one tall tower. `fold=False` switches it off."""
    if mode == "rows":
        return layout_rows(spec, items, nested, aspect, maxw, per_row, snake, order_flow)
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
    if mode in ("column", "grid"):
        rank = {i: 0 for i in ids}
        if fold and len(items) > 1 and not any("rank" in n for n in items):
            # split the stack into k side-by-side stacks of similar height; k by aspect (or `cols`)
            rg = (NESTED_ROW_GAP if nested else ROW_GAP) + (SIZE_LABEL * LH + 50)
            hs = [n["_slot_h"] for n in items]

            def chunks(k: int) -> list[list[int]]:
                target = (sum(hs) + rg * (len(hs) - k)) / k
                out, cur, ch = [], [], 0.0
                for i, h in enumerate(hs):
                    left_items, left_chunks = len(hs) - i, k - len(out)
                    if cur and (ch + h > target * 1.08 or left_items < left_chunks) and len(out) < k - 1:
                        out.append(cur); cur, ch = [], 0.0
                    cur.append(i); ch += h + rg
                out.append(cur)
                return out

            best = None
            for k in ([int(cols)] if cols else range(1, len(items) + 1)):
                ch = chunks(k)
                W = sum(max(items[i]["_slot_w"] for i in c) for c in ch) + (len(ch) - 1) * (90 if nested else COL_GAP_MIN)
                H = max(sum(hs[i] + rg for i in c) - rg for c in ch)
                sc = _fold_score(W, H, aspect, maxw)
                if best is None or sc < best[0] - 1e-9:
                    best = (sc, ch)
            for r_, c in enumerate(best[1]):
                for i in c:
                    rank[items[i]["id"]] = r_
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
    # connector pills that only feed a box ("[A] from X ->") sit directly left of it, not in column 0
    stub_in = [n["id"] for n in items if n.get("stub") and n["id"].endswith("_in")]   # a list: set order made layouts differ between runs
    for sid in stub_in:
        tr = [rank[b_] for a_, b_, _ in gedges if a_ == sid and b_ in rank]
        if tr and mode not in ("column", "grid"):
            rank[sid] = max(min(tr) - 1, 0)
    for n in items:
        if "rank" in n:
            rank[n["id"]] = int(n["rank"])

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
            preds = [slot[a] for a, b, _ in gedges if b == n["id"] and a in slot and rank[a] < c and a not in stub_in]
            return (sum(preds) / len(preds) if preds else float(order[n["id"]]), order[n["id"]])
        col.sort(key=key)
        for k, n in enumerate(col):
            slot[n["id"]] = k
    # put each incoming-connector pill at the height of the box it feeds
    for sid in stub_in:
        tgt = next((b_ for a_, b_, _ in gedges if a_ == sid), None)
        if tgt is None or tgt not in slot:
            continue
        col = cols[rank[sid]]
        tcol = cols[rank[tgt]]
        col.remove(next(n for n in col if n["id"] == sid))
        want = round(slot[tgt] * len(col) / max(len(tcol), 1))
        col.insert(min(want, len(col)), next(n for n in items if n["id"] == sid))
        for k, n in enumerate(col):
            slot[n["id"]] = k

    # gaps between columns sized for labels sitting in them
    gaps = []
    for c in range(max(ncols - 1, 0)):
        crossing = [e for a, b, e in gedges if min(rank[a], rank[b]) <= c < max(rank[a], rank[b])]
        lw = [text_w(e["label"], SIZE_LABEL) for e in crossing if e.get("label")]
        if nested:  # sub-parts sit close together inside their parent
            base = 90 if crossing else 36
        else:
            base = COL_GAP_MIN
        gaps.append(max(base, (max(lw) + 140) if lw else 0))
    row_gap = NESTED_ROW_GAP if nested else ROW_GAP
    vlabels = [text_w(e.get("label", ""), SIZE_LABEL) for a, b, e in gedges if e.get("label") and rank[a] == rank[b]]
    if vlabels:
        row_gap = max(row_gap, SIZE_LABEL * LH + 50)

    col_w = [max(n["_slot_w"] for n in col) if col else 0 for col in cols]
    col_h = [sum(n["_slot_h"] for n in col) + row_gap * max(len(col) - 1, 0) for col in cols]

    # fold the columns into bands stacked vertically when the strip is too wide for the target aspect
    band_gap = max(row_gap * 2, 80 if nested else 150)

    def bands_for(k: int) -> list[tuple[int, int]]:
        total = sum(col_w) + sum(gaps)
        target, out, start, acc = total / k, [], 0, 0.0
        for c in range(ncols):
            w_c = col_w[c] + (gaps[c] if c < len(gaps) else 0)
            if c > start and acc + col_w[c] > target * 1.05 and len(out) < k - 1 and ncols - c >= k - len(out):
                out.append((start, c)); start, acc = c, 0.0
            acc += w_c
        out.append((start, ncols))
        return out

    def measure_bands(bands):
        bw = [sum(col_w[s:e]) + sum(gaps[s:e - 1]) for s, e in bands]
        bh = [max(col_h[s:e]) for s, e in bands]
        return bw, bh, max(bw), sum(bh) + band_gap * (len(bands) - 1)

    bands = [(0, ncols)]
    if fold and ncols > 1 and mode not in ("column", "grid"):
        best = None
        for k in range(1, ncols + 1):
            bs = bands_for(k)
            _, _, W, H = measure_bands(bs)
            sc = _fold_score(W, H, aspect, maxw)
            if best is None or sc < best[0] - 1e-9:
                best = (sc, bs)
        bands = best[1]
    bw, bh, gw, gh = measure_bands(bands)
    if back:
        gh += 60  # room for loop-back lanes underneath
    pos: dict[str, tuple[float, float]] = {}
    oy = 0.0
    for bi, (s, e) in enumerate(bands):
        x = 0.0
        for c in range(s, e):
            y = oy + (bh[bi] - col_h[c]) / 2
            for n in cols[c]:
                pos[n["id"]] = (x + (col_w[c] - n["_slot_w"]) / 2, y)
                y += n["_slot_h"] + row_gap
            x += col_w[c] + (gaps[c] if c < len(gaps) and c < e - 1 else 0)
        oy += bh[bi] + band_gap
    return pos, gw, gh


# ---------------------------------------------------------------- placing
def place(spec: Spec, b: Builder, n: dict, sx: float, sy: float, boxes: dict) -> None:
    """sx, sy = top-left of the node's slot (note sits above the box)."""
    x = sx + (n["_slot_w"] - n["_w"]) / 2
    y = sy + n["_note_h"]
    w, h, pad = n["_w"], n["_h"], n["_pad"]
    section = n.get("_section", False)
    if n["_note_lines"]:
        b.text(f"note_{n['id']}", sx, sy, n["_note_lines"], SIZE_BODY, color=RED)
    b.rect(f"box_{n['id']}", x, y, w, h, dashed=n.get("dashed", False))
    boxes[n["id"]] = (x, y, w, h)
    ty = y + pad
    tw_ = text_w("\n".join(n["_title_lines"]), n["_tsize"])
    tx, talign = x + (w - tw_) / 2, "center"
    if section:  # a wide frame with a centred title leaves the title far from most of the content
        how = spec.data.get("sectionTitleAlign", "auto")
        if how == "left" or (how == "auto" and w > 1.8 * tw_ + 2 * pad):
            tx, talign = x + pad, "left"
    b.text(f"title_{n['id']}", tx, ty, n["_title_lines"], n["_tsize"], align=talign)
    ty += block_h(n["_title_lines"], n["_tsize"])
    if n.get("_cols"):
        ty += HEAD_GAP
        cx = x + pad
        for ci, (lines_, cw_) in enumerate(zip(n["_cols"], n["_colw"])):
            b.text(f"desc_{n['id']}" + (f"~c{ci}" if ci else ""), cx, ty, lines_, SIZE_BODY)
            cx += cw_ + COL_TEXT_GAP
    elif n["_desc_lines"]:
        ty += HEAD_GAP
        dw = text_w("\n".join(n["_desc_lines"]), SIZE_BODY)
        # descriptions are left-aligned; in a box wider than the text, centre the block
        dx = x + max(pad, (w - dw) / 2) if spec.kids(n) else x + pad
        b.text(f"desc_{n['id']}", dx, ty, n["_desc_lines"], SIZE_BODY)
        ty += block_h(n["_desc_lines"], SIZE_BODY)
    if "_group" in n:
        pos, gw, gh = n["_group"]
        gx = x + (w - gw) / 2
        gy = ty + (SECTION_TITLE_GAP if section else CHILD_GAP)
        for k in spec.kids(n):
            px, py = pos[k["id"]]
            place(spec, b, k, gx + px, gy + py, boxes)


# ---------------------------------------------------------------- routing
def _hits(seg, box, pad=6) -> bool:
    (x1, y1), (x2, y2) = seg
    bx, by, bw, bh = box
    bx, by, bw, bh = bx - pad, by - pad, bw + 2 * pad, bh + 2 * pad
    lo_x, hi_x = min(x1, x2), max(x1, x2)
    lo_y, hi_y = min(y1, y2), max(y1, y2)
    return lo_x < bx + bw and hi_x > bx and lo_y < by + bh and hi_y > by


def route(spec: Spec, boxes: dict, e: dict, lane_counter: list[int]):
    a, z = e["from"], e["to"]
    S, T = boxes[a], boxes[z]
    sx, sy, sw, sh = S
    tx, ty, tw_, th = T
    skip = {a, z, *spec.ancestors(a), *spec.ancestors(z)}
    obstacles = [bx for nid, bx in boxes.items() if nid not in skip]

    def clear(pts):
        segs = list(zip(pts, pts[1:]))
        # ignore the first/last few px so touching the own box edge is fine
        return not any(_hits(s, o) for s in segs for o in obstacles)

    G = ARROW_GAP
    if tx >= sx + sw + 10:  # target to the right: main left-to-right case
        lo, hi = max(sy, ty), min(sy + sh, ty + th)
        if hi - lo >= 24:
            yy = (lo + hi) / 2
            pts = [(sx + sw + G, yy), (tx - G, yy)]
            if clear(pts):
                return pts
        y1, y2 = sy + sh / 2, ty + th / 2
        for mx in ((sx + sw + tx) / 2, tx - 40, sx + sw + 40):
            pts = [(sx + sw + G, y1), (mx, y1), (mx, y2), (tx - G, y2)]
            if clear(pts):
                return pts
        x1, x2 = sx + sw + 30, tx - 30
        band = [o for o in obstacles if o[0] < x2 and o[0] + o[2] > x1]
        above = min([o[1] for o in band] + [y1, y2]) - 40
        below = max([o[1] + o[3] for o in band] + [y1, y2]) + 40
        lane = above if abs(above - y1) + abs(above - y2) <= abs(below - y1) + abs(below - y2) else below
        return [(sx + sw + G, y1), (x1, y1), (x1, lane), (x2, lane), (x2, y2), (tx - G, y2)]
    if ty >= sy + sh + 10 or ty + th <= sy - 10:  # stacked vertically
        down = ty >= sy + sh + 10
        ys, ye = (sy + sh + G, ty - G) if down else (sy - G, ty + th + G)
        lo, hi = max(sx, tx), min(sx + sw, tx + tw_)
        if hi - lo >= 24:
            xx = (lo + hi) / 2
            pts = [(xx, ys), (xx, ye)]
            if clear(pts):
                return pts
        x1, x2 = sx + sw / 2, tx + tw_ / 2
        my = (ys + ye) / 2
        return [(x1, ys), (x1, my), (x2, my), (x2, ye)]
    # target to the left (loop back): go under both boxes, or over them if under is blocked
    x1, x2 = sx + sw / 2, tx + tw_ / 2
    band = [o for o in obstacles if o[0] < max(x1, x2) + 20 and o[0] + o[2] > min(x1, x2) - 20]
    k = 18 * lane_counter[0]
    lane_counter[0] += 1
    floor = max([o[1] + o[3] for o in band] + [sy + sh, ty + th])
    under = [(x1, sy + sh + G), (x1, floor + 30 + k), (x2, floor + 30 + k), (x2, ty + th + G)]
    ceil = min([o[1] for o in band] + [sy, ty])
    over = [(x1, sy - G), (x1, ceil - 30 - k), (x2, ceil - 30 - k), (x2, ty - G)]
    for pts in (under, over):
        if clear(pts):
            return pts
    # both blocked: leave from the sides and go around everything underneath
    lane = floor + 30 + k
    return [(sx + sw + G, sy + sh / 2), (sx + sw + 24, sy + sh / 2), (sx + sw + 24, lane),
            (tx - 24, lane), (tx - 24, ty + th / 2), (tx - G, ty + th / 2)]


def label_anchor(pts):
    """Where Excalidraw puts an arrow's bound label (middle point / middle segment)."""
    n = len(pts)
    if n % 2 == 1:
        return pts[n // 2]
    p, q = pts[n // 2 - 1], pts[n // 2]
    return ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)


def add_arrow(b: Builder, idx: int, e: dict, pts, boxes, labelpos=None) -> None:
    aid = f"arrow_{idx}_{e['from']}_{e['to']}"
    if labelpos is not None and e.get("label"):
        pts = shape_for_label(pts, *labelpos)
    x0, y0 = pts[0]
    rel = [[round(px - x0, 2), round(py - y0, 2)] for px, py in pts]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    el = b._base(aid, "arrow", x0, y0, max(xs) - min(xs), max(ys) - min(ys))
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
    if e.get("label"):
        lines = e["label"].split("\n")
        lw = text_w(e["label"], SIZE_LABEL)
        lh = block_h(lines, SIZE_LABEL)
        cx, cy = label_anchor(pts)
        lx, ly = cx - lw / 2, cy - lh / 2
        t = b.text(f"label_{aid}", lx, ly, lines, SIZE_LABEL, align="center", container=aid, w=lw)
        t["labelPosition"] = 0.5
        el["boundElements"] = [{"id": t["id"], "type": "text"}]


# ---------------------------------------------------------------- grid router (obstacle-aware)
INFL = 6       # obstacles are inflated by this before routing
LANE = 10      # routing lanes run this far outside an obstacle's raw edge
STUB = 12      # an arrow leaves / enters a box straight for ARROW_GAP + STUB px
BEND = 70      # cost of a bend (px-equivalent)
OVERLAP = 7.0  # cost per px of running on top of another arrow
CROSS = 110    # cost of crossing another arrow
REUSE_PORT = 500
CROSS_BORDER = 260  # cost of crossing the border of a container the arrow does not belong to
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))  # 0 right, 1 left, 2 down, 3 up (also "side" ids)
INWARD = {0: 1, 1: 0, 2: 3, 3: 2}


def collect_obstacles(spec: Spec, b: Builder) -> list[tuple]:
    """Rectangles arrows must not run through: leaf boxes, headings of containers, red notes."""
    out = []
    for el in b.elements:
        i = el["id"]
        r = (el["x"], el["y"], el["width"], el["height"])
        if el["type"] == "rectangle" and i.startswith("box_"):
            if not spec.kids(spec.nodes[i[4:]]):
                out.append(r)
        elif el["type"] == "text" and not el.get("containerId") and i.startswith(("title_", "desc_", "note_", "diagram_title")):
            nid = re.sub(r"~c\d+$", "", i.split("_", 1)[1]) if "_" in i else ""
            n = spec.nodes.get(nid)
            if i.startswith("note_") or i == "diagram_title" or (n is not None and spec.kids(n)):
                out.append(r)
    return out


def side_ports(box):
    """Candidate attachment points on a box: (side, edge point, stub point). side 0=right 1=left 2=down 3=up."""
    x, y, w, h = box
    d = ARROW_GAP + STUB

    def fracs(length):
        fs = [0.5]
        for f in (0.3, 0.7, 0.15, 0.85):
            if length * min(f, 1 - f) >= 22 and all(abs(length * (f - g)) >= 26 for g in fs):
                fs.append(f)
        return fs
    ports = []
    for f in fracs(h):
        py = y + h * f
        ports.append((0, (x + w + ARROW_GAP, py), (x + w + d, py)))
        ports.append((1, (x - ARROW_GAP, py), (x - d, py)))
    for f in fracs(w):
        px = x + w * f
        ports.append((2, (px, y + h + ARROW_GAP), (px, y + h + d)))
        ports.append((3, (px, y - ARROW_GAP), (px, y - d)))
    return ports


def natural_sides(S, T):
    """Sides an arrow most naturally leaves the source / enters the target."""
    sx, sy, sw, sh = S
    tx, ty, tw_, th = T
    if tx + tw_ <= sx - 10:
        return {2}, {2}              # backwards: loop underneath
    if tx >= sx + sw + 10:
        return {0}, {1}
    if ty >= sy + sh + 10:
        return {2}, {3}
    if ty + th <= sy - 10:
        return {3}, {2}
    return {2}, {2}


def _near(arr, v):
    import bisect
    k = bisect.bisect_left(arr, v)
    c = [j for j in (k - 1, k) if 0 <= j < len(arr)]
    return min(c, key=lambda j: abs(arr[j] - v))


def _densify(vals, step=170):
    out: list[float] = []
    for v in vals:
        if out and v - out[-1] < 2.5:
            continue
        if out and v - out[-1] > step:
            prev, k = out[-1], int((v - out[-1]) // step) + 1
            out.extend(prev + (v - prev) * j / k for j in range(1, k))
        out.append(v)
    return out


class GridRouter:
    """Orthogonal A* router on a sparse grid. Avoids boxes and text, prefers few bends, spreads arrows
    over different attachment points and avoids running on top of / crossing earlier arrows."""

    def __init__(self, spec: Spec, b: Builder, boxes: dict) -> None:
        self.spec, self.boxes = spec, boxes
        self.obst = [(x - INFL, y - INFL, x + w + INFL, y + h + INFL) for x, y, w, h in collect_obstacles(spec, b)]
        xs, ys = set(), set()
        m = LANE - INFL
        for (x0, y0, x1, y1) in self.obst:
            xs.update((x0 - m, x1 + m))
            ys.update((y0 - m, y1 + m))
        self.edge_ports: dict[int, tuple[list, list]] = {}
        for i, e in enumerate(spec.edges):
            S, T = boxes[e["from"]], boxes[e["to"]]
            sp, tp = side_ports(S), side_ports(T)
            sx, sy, sw, sh = S
            tx, ty, tw_, th = T
            d = ARROW_GAP + STUB
            lo, hi = max(sy, ty), min(sy + sh, ty + th)
            if hi - lo >= 24 and tx >= sx + sw + 10:           # straight horizontal arrow possible
                yy = (lo + hi) / 2
                sp.append((0, (sx + sw + ARROW_GAP, yy), (sx + sw + d, yy)))
                tp.append((1, (tx - ARROW_GAP, yy), (tx - d, yy)))
            lo, hi = max(sx, tx), min(sx + sw, tx + tw_)
            if hi - lo >= 24 and ty >= sy + sh + 10:           # straight vertical arrow possible
                xx = (lo + hi) / 2
                sp.append((2, (xx, sy + sh + ARROW_GAP), (xx, sy + sh + d)))
                tp.append((3, (xx, ty - ARROW_GAP), (xx, ty - d)))
            sp = [p for p in sp if not self._blocked_pt(*p[2])]
            tp = [p for p in tp if not self._blocked_pt(*p[2])]
            self.edge_ports[i] = (sp, tp)
            for _, _, st in sp + tp:
                xs.add(round(st[0], 1))
                ys.add(round(st[1], 1))
        self.xs, self.ys = _densify(sorted(xs)), _densify(sorted(ys))
        # grid lines closer than 14 px are the same lane for the eye: used-lane checks look at them too
        self.nbx = [[j for j, v in enumerate(self.xs) if abs(v - u) < 14] for u in self.xs]
        self.nby = [[j for j, v in enumerate(self.ys) if abs(v - u) < 14] for u in self.ys]
        self._masks()
        self._border_masks()
        self.hused: set = set()
        self.vused: set = set()
        self.nodeH: set = set()
        self.nodeV: set = set()
        self.port_used: set = set()

    def _blocked_pt(self, px, py):
        return any(x0 < px < x1 and y0 < py < y1 for x0, y0, x1, y1 in self.obst)

    def _border_masks(self):
        """For every unit move, which container borders it crosses (arrows should not wander into
        containers they have no business in; crossing a border costs CROSS_BORDER)."""
        import bisect
        nx, ny = len(self.xs), len(self.ys)
        self.hcross = [[None] * max(nx - 1, 1) for _ in range(ny)]
        self.vcross = [[None] * max(ny - 1, 1) for _ in range(nx)]
        for nid, (x, y, w, h) in self.boxes.items():
            if not self.spec.kids(self.spec.nodes[nid]):
                continue
            for bx in (x, x + w):
                ix = bisect.bisect_right(self.xs, bx) - 1
                if not 0 <= ix < nx - 1:
                    continue
                for iy in range(bisect.bisect_right(self.ys, y), bisect.bisect_left(self.ys, y + h)):
                    self.hcross[iy][ix] = (self.hcross[iy][ix] or ()) + (nid,)
            for by in (y, y + h):
                iy = bisect.bisect_right(self.ys, by) - 1
                if not 0 <= iy < ny - 1:
                    continue
                for ix in range(bisect.bisect_right(self.xs, x), bisect.bisect_left(self.xs, x + w)):
                    self.vcross[ix][iy] = (self.vcross[ix][iy] or ()) + (nid,)

    def _masks(self):
        import bisect
        nx, ny = len(self.xs), len(self.ys)
        self.hblock = [[False] * max(nx - 1, 1) for _ in range(ny)]
        self.vblock = [[False] * max(ny - 1, 1) for _ in range(nx)]
        self.nblock = [[False] * ny for _ in range(nx)]
        for (x0, y0, x1, y1) in self.obst:
            ia, ib = bisect.bisect_right(self.ys, y0), bisect.bisect_left(self.ys, y1)   # rows strictly inside
            ja, jb = bisect.bisect_right(self.xs, x0), bisect.bisect_left(self.xs, x1)   # cols strictly inside
            for iy in range(ia, ib):
                for ix in range(max(ja - 1, 0), min(jb, nx - 1)):
                    self.hblock[iy][ix] = True
                for ix in range(ja, jb):
                    self.nblock[ix][iy] = True
            for ix in range(ja, jb):
                for iy in range(max(ia - 1, 0), min(ib, ny - 1)):
                    self.vblock[ix][iy] = True

    def route(self, idx: int, e: dict):
        import heapq
        S, T = self.boxes[e["from"]], self.boxes[e["to"]]
        sp, tp = self.edge_ports[idx]
        if not sp or not tp:
            return None
        ns, nt = natural_sides(S, T)
        own = {e["from"], e["to"], *self.spec.ancestors(e["from"]), *self.spec.ancestors(e["to"])}

        def border_cost(ids):
            return CROSS_BORDER * sum(1 for i in ids if i not in own) if ids else 0

        def pen(side, natural, pt):
            nat_axis = next(iter(natural)) // 2
            p = 0 if side in natural else (130 if side // 2 != nat_axis else 420)
            return p + (REUSE_PORT if (round(pt[0]), round(pt[1])) in self.port_used else 0)

        goals: dict[tuple[int, int], list] = {}
        for side, pt, st in tp:
            node = (_near(self.xs, st[0]), _near(self.ys, st[1]))
            goals.setdefault(node, []).append((pen(side, nt, pt), side, pt))
        gl = [(self.xs[a], self.ys[c]) for a, c in goals]

        def h(ix, iy):
            return min(abs(self.xs[ix] - gx) + abs(self.ys[iy] - gy) for gx, gy in gl)

        heap: list = []
        best: dict = {}
        parent: dict = {}
        cnt = 0
        for side, pt, st in sp:
            ix, iy = _near(self.xs, st[0]), _near(self.ys, st[1])
            g0 = pen(side, ns, pt)
            key = (ix, iy, side)
            if g0 < best.get(key, 1e18):
                best[key] = g0
                parent[key] = ("start", pt)
                cnt += 1
                heapq.heappush(heap, (g0 + h(ix, iy), cnt, ("s", g0, ix, iy, side)))
        nx, ny = len(self.xs), len(self.ys)
        result = None
        pops = 0
        while heap:
            f, _, item = heapq.heappop(heap)
            if item[0] == "f":
                result = item
                break
            _, g, ix, iy, d = item
            if g > best.get((ix, iy, d), 1e18) + 1e-9:
                continue
            pops += 1
            if pops > 400000:
                return None
            for gp, side, pt in goals.get((ix, iy), ()):
                extra = 0 if d == INWARD[side] else BEND
                if d == side:
                    extra += 5000
                tot = g + gp + extra
                cnt += 1
                heapq.heappush(heap, (tot, cnt, ("f", tot, (ix, iy, d), side, pt)))
            for nd, (dx, dy) in enumerate(DIRS):
                jx, jy = ix + dx, iy + dy
                if not (0 <= jx < nx and 0 <= jy < ny) or self.nblock[jx][jy]:
                    continue
                if dx:
                    lo = min(ix, jx)
                    if self.hblock[iy][lo]:
                        continue
                    seg = abs(self.xs[jx] - self.xs[ix])
                    c = seg + (BEND if nd != d else 0)
                    if any((lo, r_) in self.hused for r_ in self.nby[iy]):
                        c += OVERLAP * seg
                    if (jx, jy) in self.nodeV:
                        c += CROSS
                    c += border_cost(self.hcross[iy][lo])
                else:
                    lo = min(iy, jy)
                    if self.vblock[ix][lo]:
                        continue
                    seg = abs(self.ys[jy] - self.ys[iy])
                    c = seg + (BEND if nd != d else 0)
                    if any((c_, lo) in self.vused for c_ in self.nbx[ix]):
                        c += OVERLAP * seg
                    if (jx, jy) in self.nodeH:
                        c += CROSS
                    c += border_cost(self.vcross[ix][lo])
                ng = g + c
                key = (jx, jy, nd)
                if ng < best.get(key, 1e18):
                    best[key] = ng
                    parent[key] = (ix, iy, d)
                    cnt += 1
                    heapq.heappush(heap, (ng + h(jx, jy), cnt, ("s", ng, jx, jy, nd)))
        if result is None:
            return None
        _, _, (ix, iy, d), side, endpt = result
        nodes = []
        key = (ix, iy, d)
        while True:
            nodes.append((self.xs[key[0]], self.ys[key[1]]))
            par = parent[key]
            if par[0] == "start":
                startpt = par[1]
                break
            key = par
        nodes.reverse()
        pts = [startpt] + nodes + [endpt]
        pts = self._simplify(pts)
        self._mark(pts, startpt, endpt)
        return pts

    @staticmethod
    def _simplify(pts):
        out = []
        for p in pts:
            if out and abs(out[-1][0] - p[0]) < 0.01 and abs(out[-1][1] - p[1]) < 0.01:
                continue
            out.append(p)
        k = 1
        while k < len(out) - 1:
            a, b_, c = out[k - 1], out[k], out[k + 1]
            if (abs(a[0] - b_[0]) < 0.01 and abs(b_[0] - c[0]) < 0.01) or (abs(a[1] - b_[1]) < 0.01 and abs(b_[1] - c[1]) < 0.01):
                del out[k]
            else:
                k += 1
        return out

    def _mark(self, pts, startpt, endpt):
        self.port_used.add((round(startpt[0]), round(startpt[1])))
        self.port_used.add((round(endpt[0]), round(endpt[1])))
        for p, q in zip(pts[1:-1], pts[2:-1]):
            if abs(p[1] - q[1]) < 0.01:
                iy = _near(self.ys, p[1])
                a, c = sorted((_near(self.xs, p[0]), _near(self.xs, q[0])))
                for ix in range(a, c):
                    self.hused.add((ix, iy))
                for ix in range(a, c + 1):
                    self.nodeH.add((ix, iy))
            else:
                ix = _near(self.xs, p[0])
                a, c = sorted((_near(self.ys, p[1]), _near(self.ys, q[1])))
                for iy in range(a, c):
                    self.vused.add((ix, iy))
                for iy in range(a, c + 1):
                    self.nodeV.add((ix, iy))


def route_all(spec: Spec, b: Builder, boxes: dict) -> list:
    """Route every edge. Short edges first so long ones bend around them. Falls back to the simple router."""
    gr = GridRouter(spec, b, boxes)
    order = sorted(range(len(spec.edges)), key=lambda i: _dist(boxes, spec.edges[i]))
    result: dict[int, list] = {}
    lane_counter = [0]
    for i in order:
        e = spec.edges[i]
        pts = gr.route(i, e)
        if pts is None or len(pts) < 2:
            pts = route(spec, boxes, e, lane_counter)
        result[i] = pts
    return [result[i] for i in range(len(spec.edges))]


def _dist(boxes, e):
    a, z = boxes[e["from"]], boxes[e["to"]]
    return abs(a[0] - z[0]) + abs(a[1] - z[1])


# ---------------------------------------------------------------- label placement
def _seg_len(p, q):
    return abs(p[0] - q[0]) + abs(p[1] - q[1])


def _rect_hit(r1, r2, pad=0):
    return (r1[0] < r2[0] + r2[2] + pad and r1[0] + r1[2] > r2[0] - pad
            and r1[1] < r2[1] + r2[3] + pad and r1[1] + r1[3] > r2[1] - pad)


def _seg_rect(p, q, r, pad=1):
    return (min(p[0], q[0]) < r[0] + r[2] + pad and max(p[0], q[0]) > r[0] - pad
            and min(p[1], q[1]) < r[1] + r[3] + pad and max(p[1], q[1]) > r[1] - pad)


def place_labels(spec: Spec, b: Builder, all_pts: list) -> dict[int, tuple[int, tuple[float, float]]]:
    """Excalidraw draws a bound arrow label centred on the middle segment of the arrow. So we choose, per
    labelled edge, the spot P on one of its segments where a label centred on P touches no box, text, other
    label or other arrow, and later shape the arrow's points so that P is its middle (see `shape_for_label`).
    Returns idx -> (segment index, P)."""
    obst = [(x - 2, y - 2, w + 4, h + 4) for x, y, w, h in collect_obstacles(spec, b)]
    placed: list[tuple] = []
    out: dict[int, tuple[int, tuple[float, float]]] = {}
    labelled = [i for i, e in enumerate(spec.edges) if e.get("label")]
    labelled.sort(key=lambda i: len(spec.edges[i]["label"]), reverse=True)  # long labels choose first
    for i in labelled:
        e = spec.edges[i]
        pts = all_pts[i]
        lines = e["label"].split("\n")
        lw, lh = text_w(e["label"], SIZE_LABEL) + 8, block_h(lines, SIZE_LABEL) + 4
        segs = list(zip(pts, pts[1:]))
        total = sum(_seg_len(p, q) for p, q in segs) or 1
        want = e.get("labelAt")  # optional: "start" | "mid" | "end" | 0..1 along the path
        if isinstance(want, str):
            want = {"start": 0.12, "mid": 0.5, "end": 0.88}.get(want)
        cands, run = [], 0.0
        for k, (p, q) in enumerate(segs):
            L = _seg_len(p, q)
            horiz = abs(p[1] - q[1]) < 0.01
            need = (lw if horiz else lh) + 16
            for t in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
                if L * min(t, 1 - t) < 10:
                    continue
                cx, cy = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
                frac = (run + L * t) / total
                bias = abs(frac - want) * 300 if want is not None else abs(t - 0.5) * 20
                if L < need:
                    bias += 300
                cands.append((bias, cx, cy, k))
            run += L
        best = None
        for base, cx, cy, k in sorted(cands)[:80]:
            r = (cx - lw / 2, cy - lh / 2, lw, lh)
            score = base + 1000 * sum(_rect_hit(r, o) for o in obst) + 1000 * sum(_rect_hit(r, o, 3) for o in placed)
            for j, ptsj in enumerate(all_pts):
                hits = sum(_seg_rect(p, q, r, 2) for p, q in zip(ptsj, ptsj[1:]))
                if j == i:
                    hits = max(hits - 1, 0)  # its own segment passes under the label by design
                score += hits * 400
            if best is None or score < best[0]:
                best = (score, cx, cy, k)
            if score < 60:
                break
        _, cx, cy, k = best
        out[i] = (k, (cx, cy))
        placed.append((cx - lw / 2, cy - lh / 2, lw, lh))
    return out


def shape_for_label(pts: list, k: int, P: tuple[float, float]) -> list:
    """Return pts with extra collinear points so that the middle segment of the polyline is a tiny segment
    centred on P (on segment k). Excalidraw puts bound labels at the middle of the middle segment."""
    p, q = pts[k], pts[k + 1]
    L = _seg_len(p, q) or 1
    ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
    d = min(3.0, L / 4)
    a = (P[0] - ux * d, P[1] - uy * d)
    z = (P[0] + ux * d, P[1] + uy * d)
    before = list(pts[:k + 1]) + [a]
    after = [z] + list(pts[k + 1:])

    def pad(lst, front):
        # add a collinear point in the middle of the first (front=True) or last segment of a list
        if front:
            lst.insert(1, ((lst[0][0] + lst[1][0]) / 2, (lst[0][1] + lst[1][1]) / 2))
        else:
            lst.insert(len(lst) - 1, ((lst[-1][0] + lst[-2][0]) / 2, (lst[-1][1] + lst[-2][1]) / 2))
    while len(before) < len(after):
        pad(before, front=True)    # splits the very first segment: keeps the middle where we want it
    while len(after) < len(before):
        pad(after, front=False)
    return before + after


# ---------------------------------------------------------------- main build
def order_sections(spec: Spec) -> list[dict]:
    """Order sections so that sections that feed others come first (cross-section edges), keeping spec order otherwise."""
    secs = spec.sections
    sec_of = {}
    for s in secs:
        stack = [s]
        while stack:
            n = stack.pop()
            sec_of[n["id"]] = s["id"]
            stack.extend(spec.kids(n))
    succ = {s["id"]: [] for s in secs}
    indeg = {s["id"]: 0 for s in secs}
    for e in spec.orig_edges:
        a, z = sec_of.get(e["from"]), sec_of.get(e["to"])
        if a and z and a != z and z not in succ[a]:
            succ[a].append(z)
    # DFS-based cycle breaking: drop edges that close a cycle, then Kahn in spec order
    state: dict[str, int] = {}
    keep = {k: [] for k in succ}

    def dfs(u):
        state[u] = 1
        for v in succ[u]:
            if state.get(v) == 1:
                continue
            keep[u].append(v)
            if v not in state:
                dfs(v)
        state[u] = 2
    for k in succ:
        if k not in state:
            dfs(k)
    for u in keep:
        for v in keep[u]:
            indeg[v] += 1
    out, ready = [], [s["id"] for s in secs if indeg[s["id"]] == 0]
    byid = {s["id"]: s for s in secs}
    pos = {s["id"]: i for i, s in enumerate(secs)}
    while ready:
        ready.sort(key=lambda k: pos[k])
        u = ready.pop(0)
        out.append(byid[u])
        for v in keep[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                ready.append(v)
    return out


def _pick_page_width(sections: list[dict], gap: float, aspect: float) -> float:
    """Row width limit that makes the wrapped page closest to `aspect` : 1 (width : height)."""
    import math
    widths = [s["_slot_w"] for s in sections]
    cands = set()
    for i in range(len(widths)):
        acc = 0.0
        for j in range(i, len(widths)):
            acc += widths[j] + (gap if j > i else 0)
            cands.add(acc)
    best = None
    for mw in sorted(cands):
        if mw < max(widths):
            continue
        x = top = rowh = used = 0.0
        for s in sections:
            if x > 0 and x + s["_slot_w"] > mw:
                x, top, rowh = 0.0, top + rowh + gap, 0.0
            x += s["_slot_w"] + gap
            used = max(used, x - gap)
            rowh = max(rowh, s["_slot_h"])
        W, H = used, top + rowh
        sc = abs(math.log(max(W, 1) / max(H, 1) / aspect))
        if best is None or sc < best[0] - 1e-9 or (abs(sc - best[0]) <= 1e-9 and W * H < best[2]):
            best = (sc, mw, W * H)
    return best[1] if best else 5600.0


def build(data: dict, with_spec: bool = False):
    spec = Spec(data)
    b = Builder()
    boxes: dict[str, tuple] = {}
    if spec.sections:
        for s in spec.sections:
            measure(spec, s)
        mode = data.get("sectionsLayout", "auto")   # auto (wrap into rows) | row | column
        gap = float(data.get("sectionGap", SECTION_GAP))
        ordered = order_sections(spec) if data.get("orderSections", True) else spec.sections
        if "maxWidth" in data:
            maxw = float(data["maxWidth"])
        else:  # pick the row width that gives the page a landscape aspect (default 1.5 : 1)
            maxw = _pick_page_width(ordered, gap, float(data.get("aspect", 1.5)))
        x = top = rowh = 0.0
        for s in ordered:
            if mode == "column":
                place(spec, b, s, 0.0, top, boxes)
                top += s["_slot_h"] + gap
                continue
            if mode == "auto" and x > 0 and x + s["_slot_w"] > maxw:
                x, top, rowh = 0.0, top + rowh + gap, 0.0
            place(spec, b, s, x, top, boxes)
            x += s["_slot_w"] + gap
            rowh = max(rowh, s["_slot_h"])
    else:
        for n in spec.top_nodes:
            measure(spec, n)
        pos, gw, gh = layout_group(spec, spec.top_nodes, data.get("layout", "flow"), nested=False)
        oy = 0.0
        if data.get("title"):
            lines = wrap(data["title"], SIZE_SECTION, 900)
            b.text("diagram_title", (gw - text_w("\n".join(lines), SIZE_SECTION)) / 2, 0, lines, SIZE_SECTION, align="center")
            oy = block_h(lines, SIZE_SECTION) + SECTION_TITLE_GAP
        for n in spec.top_nodes:
            px, py = pos[n["id"]]
            place(spec, b, n, px, oy + py, boxes)

    all_pts = route_all(spec, b, boxes)
    lpos = place_labels(spec, b, all_pts)
    for i, e in enumerate(spec.edges):
        add_arrow(b, i, e, all_pts[i], boxes, lpos.get(i))
    return (b.elements, spec) if with_spec else b.elements


# ---------------------------------------------------------------- layout lint
def _seg_hits_rect(p, q, r, pad=2) -> bool:
    x, y, w, h = r
    lo_x, hi_x = min(p[0], q[0]), max(p[0], q[0])
    lo_y, hi_y = min(p[1], q[1]), max(p[1], q[1])
    return lo_x < x + w + pad and hi_x > x - pad and lo_y < y + h + pad and hi_y > y - pad


def lint(elements: list[dict]) -> list[str]:
    """Geometric problems the style check cannot see: arrows through text, text outside boxes, overlaps."""
    warns = []
    texts = [e for e in elements if e["type"] == "text" and not e.get("containerId")]
    labels = [e for e in elements if e["type"] == "text" and e.get("containerId")]
    rects = [e for e in elements if e["type"] == "rectangle"]
    arrows = [e for e in elements if e["type"] == "arrow"]

    def rect_of(e):
        return (e["x"], e["y"], e["width"], e["height"])

    for a in arrows:
        pts = [(a["x"] + px, a["y"] + py) for px, py in a["points"]]
        ends = {a["startBinding"]["elementId"], a["endBinding"]["elementId"]}
        for t in texts:
            if t["id"].startswith(("title_", "desc_", "note_", "diagram_title")):
                if any(_seg_hits_rect(p, q, rect_of(t)) for p, q in zip(pts, pts[1:])):
                    warns.append(f"{a['id']}: arrow passes through text {t['id']}")
        for lb in labels:
            if lb["containerId"] == a["id"]:
                continue
            if any(_seg_hits_rect(p, q, rect_of(lb)) for p, q in zip(pts, pts[1:])):
                warns.append(f"{a['id']}: arrow passes through label {lb['id']}")
    for i, t in enumerate(texts):
        if t["id"].startswith("note_"):
            continue
        for u in texts[i + 1:]:
            ax, ay, aw, ah = rect_of(t); bx, by, bw, bh = rect_of(u)
            if ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by:
                warns.append(f"text overlap: {t['id']} and {u['id']}")
    for t in texts:
        if t["id"].startswith(("desc_", "title_")):
            owner = "box_" + re.sub(r"~c\d+$", "", t["id"].split("_", 1)[1])
            r = next((x for x in rects if x["id"] == owner), None)
            if r and (t["x"] < r["x"] or t["x"] + t["width"] > r["x"] + r["width"] or t["y"] + t["height"] > r["y"] + r["height"]):
                warns.append(f"{t['id']}: text spills out of its box")

    # leaf boxes = rectangles that contain no other rectangle
    def inside(a, c):
        return a is not c and a["x"] >= c["x"] - 1 and a["y"] >= c["y"] - 1 and \
            a["x"] + a["width"] <= c["x"] + c["width"] + 1 and a["y"] + a["height"] <= c["y"] + c["height"] + 1
    leaves = [r for r in rects if not any(inside(o, r) for o in rects)]
    for a in arrows:
        pts = [(a["x"] + px, a["y"] + py) for px, py in a["points"]]
        ends = {a["startBinding"]["elementId"], a["endBinding"]["elementId"]}
        for r in leaves:
            if r["id"] in ends:
                continue
            if any(_seg_hits_rect(p, q, rect_of(r), pad=0) for p, q in zip(pts, pts[1:])):
                warns.append(f"{a['id']}: arrow runs through box {r['id']}")
    # labels: on boxes, on each other, on texts
    for i, lb in enumerate(labels):
        lr = rect_of(lb)
        for r in leaves:
            if _rects_overlap(lr, rect_of(r)):
                warns.append(f"label {lb['id']} overlaps box {r['id']}")
        for t in texts:
            if _rects_overlap(lr, rect_of(t)):
                warns.append(f"label {lb['id']} overlaps text {t['id']}")
        for u in labels[i + 1:]:
            if _rects_overlap(lr, rect_of(u)):
                warns.append(f"labels overlap: {lb['id']} and {u['id']}")
    # arrows running on top of each other (same line, overlapping range, > 30 px)
    segs = []
    for a in arrows:
        pts = [(a["x"] + px, a["y"] + py) for px, py in a["points"]]
        for p, q in zip(pts[1:-1], pts[2:-1]) if len(pts) > 3 else []:
            segs.append((a["id"], p, q))
        if len(pts) <= 3:
            segs.extend((a["id"], p, q) for p, q in zip(pts, pts[1:]))
    for i, (ia, p, q) in enumerate(segs):
        for ib, r_, s_ in segs[i + 1:]:
            if ia == ib:
                continue
            if abs(p[1] - q[1]) < .5 and abs(r_[1] - s_[1]) < .5 and abs(p[1] - r_[1]) < 9:
                ov = min(max(p[0], q[0]), max(r_[0], s_[0])) - max(min(p[0], q[0]), min(r_[0], s_[0]))
            elif abs(p[0] - q[0]) < .5 and abs(r_[0] - s_[0]) < .5 and abs(p[0] - r_[0]) < 9:
                ov = min(max(p[1], q[1]), max(r_[1], s_[1])) - max(min(p[1], q[1]), min(r_[1], s_[1]))
            else:
                continue
            if ov > 30:
                warns.append(f"arrows {ia} and {ib} run on top of each other for {ov:.0f}px")
    # overall size: the diagram must stay readable
    live = [e for e in elements if e["type"] != "arrow"]
    if live:
        W = max(e["x"] + e["width"] for e in live) - min(e["x"] for e in live)
        H = max(e["y"] + e["height"] for e in live) - min(e["y"] for e in live)
        asp = W / max(H, 1)
        if W > 9500 or H > 9500 or asp < 0.9 or asp > 2.6:
            warns.append(f"diagram is {W:.0f} x {H:.0f} px ({asp:.2f} : 1): too wide/tall/stretched to read (aim for about 3 : 2). "
                         "Put the boxes of one big section in `layout: \"rows\"` (reading order, wrapped by `aspect`/`maxWidth`/`perRow`), "
                         "use fewer, bigger sections, let box bodies run in `columns`, or split the diagram")
    # empty space: a frame whose boxes fill little of it is a sign of bad packing (long strips, tall nested parents)
    containers = [r for r in rects if any(inside(o, r) for o in rects)]
    for c in containers:
        inner = [r for r in leaves if inside(r, c)]
        area = c["width"] * c["height"]
        if area > 2_500_000 and sum(r["width"] * r["height"] for r in inner) < 0.26 * area:
            fill = sum(r["width"] * r["height"] for r in inner) / area
            warns.append(f"{c['id']}: only {fill:.0%} of this frame ({c['width']:.0f} x {c['height']:.0f} px) is boxes: "
                         "empty space makes the text tiny in any overview. Use `layout: \"rows\"` (or `perRow`), `columns` on tall boxes, or merge/shorten")
    # detours and arrows hugging a frame border
    for a in arrows:
        pts = [(a["x"] + px, a["y"] + py) for px, py in a["points"]]
        L = sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:]))
        direct = abs(pts[0][0] - pts[-1][0]) + abs(pts[0][1] - pts[-1][1])
        if L > 2800 or (L > 1400 and L > 3 * max(direct, 1)):
            kind = "a detour" if L > 1.3 * direct else "very far apart"
            warns.append(f"{a['id']}: arrow is {L:.0f} px long (end to end {direct:.0f} px): {kind}. Long arrows are hard to follow: "
                         "in a `rows` layout the order of the boxes in the spec IS the reading order: put the two boxes next to each other in the spec; "
                         "otherwise move them into the same section or use a connector stub (`\"stub\": true`)")
        ends = {a["startBinding"]["elementId"], a["endBinding"]["elementId"]}
        for r in containers:
            if r["id"] in ends:
                continue
            for p, q in zip(pts[1:-1], pts[2:-1]):
                if abs(p[0] - q[0]) < .5 and abs(p[1] - q[1]) > 200 and any(abs(p[0] - ex) < 14 for ex in (r["x"], r["x"] + r["width"])) \
                        and min(max(p[1], q[1]), r["y"] + r["height"]) - max(min(p[1], q[1]), r["y"]) > 200:
                    warns.append(f"{a['id']}: arrow runs along the border of {r['id']} for {abs(p[1] - q[1]):.0f} px (reads as a double line)")
                    break
    return list(dict.fromkeys(warns))


def _rects_overlap(a, b, pad=0) -> bool:
    return a[0] < b[0] + b[2] + pad and a[0] + a[2] > b[0] - pad and a[1] < b[1] + b[3] + pad and a[1] + a[3] > b[1] - pad


VAGUE_LABELS = {"next", "checked next", "then", "continue", "->", "→", "flow", "go", "step", "next check", "next step"}
OUTCOME_LEAD = re.compile(r"^\s*(true|false|yes|no|else|otherwise|pass(?:es)?|fail(?:s)?)\b[\s:,/()-]*", re.I)
CODEISH = set("=<>(){};/:[]+*%") | {"->", "→"}
STOPWORDS = set("the a an and or of to in on at is are was be it its this that for with as by from not no if then so we can".split())


def _words(t: str) -> set:
    return {w for w in re.findall(r"[a-z0-9_.]+", t.lower()) if w not in STOPWORDS and len(w) > 1}


def _jacc(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def depth_lint(spec: Spec) -> list[str]:
    """Hints about content that is probably still hidden, or only there to satisfy a checker. Not errors:
    fix them or knowingly accept them."""
    out = []
    raw = lambda n: n.get("_raw", n)
    def flat(v):
        if isinstance(v, dict):
            return " ".join(str(x) for x in v.values())
        if isinstance(v, list):
            return " ".join(flat(x) for x in v)
        return str(v or "")
    no_reason = re.compile(r"no (reason|rationale|measurement|source|record)|not (documented|recorded|stated|measured|validated)|undocumented|unknown|a guess|guessed", re.I)
    tunable = re.compile(r"threshold|timeout|delay|\bcap\b|limit|clamp|margin|hangover|window|interval|ttl|retries|\bmax(imum)?\b|\bmin(imum)?\b|(?<![\w.])[A-Za-z_]+\s*=\s*-?\d", re.I)
    compare = re.compile(r"[<>]=?|threshold|timeout|delay|window|clamp|hangover|\bcap\b|limit|ratio|ttl", re.I)
    is_top = lambda i: spec.parent.get(i) is None or spec.nodes[spec.parent[i]].get("_section", False)
    whys: list[tuple[str, str]] = []
    examples: list[tuple[str, str]] = []
    unknown_whys: list[str] = []
    nowhy: list[str] = []
    for nid, n in spec.nodes.items():
        r = raw(n)
        if n.get("_section") or n.get("stub"):
            continue
        has_kids = bool(spec.kids(n))
        body_fields = [k for k in ("state", "code", "example", "why", "exits") if r.get(k)]
        if n.get("ledger"):
            body_fields.append("ledger")
        desc = r.get("desc", "") or ""
        text = " ".join([desc] + [flat(r.get(k)) for k in body_fields])
        why_na, ex_na = is_na(r.get("why")), is_na(r.get("example"))   # explicit "n/a" = looked, nothing to say: answered
        why, ex = ("" if why_na else flat(r.get("why"))), ("" if ex_na else flat(r.get("example")))
        if not has_kids and not body_fields and len(desc) < 160:
            out.append(f"{nid}: thin box (title + short desc only). Answer: what is it, why, exact values, state touched, edge/failure case")
        if re.search(r"\d", text) and compare.search(text) and not ex and not ex_na and not has_kids:
            out.append(f"{nid}: has numbers and a comparison/threshold but no worked `example` (show the arithmetic with real values, one case that fires and one that does not)")
        if re.search(r"\d\s?(ms|s|sec|seconds|kHz|Hz|KB|MB|%|dB|px|samples|bytes)\b", text) and tunable.search(text) and not why and not why_na and not has_kids:
            nowhy.append(nid)
        if why:
            body = re.sub(r"^\s*why\b[^?:]*[?:]\s*", "", why, flags=re.I)
            if no_reason.search(why):
                unknown_whys.append(nid)
            elif len(body.split()) < 7:
                out.append(f"{nid}: `why` is too short to be a reason ('{why[:60]}'). A real why names the failure it prevents, the incident or the measurement behind the value")
            elif _jacc(_words(body), _words(desc)) >= 0.6:
                out.append(f"{nid}: `why` mostly repeats `desc`. A why explains the reason, not what the box does")
            whys.append((nid, body))
        if ex:
            if not re.search(r"\d", ex) and re.search(r"\d", text):
                out.append(f"{nid}: `example` contains no numbers. A worked example computes with real values (`0.83 >= 0.50 -> true`)")
            examples.append((nid, ex))
        if r.get("code") and not is_na(r.get("code")):
            for ln in (r["code"] if isinstance(r["code"], list) else [r["code"]]):
                words = len(re.findall(r"[A-Za-z]{3,}", ln))
                if words >= 6 and not any(c in ln for c in CODEISH):
                    out.append(f"{nid}: `code` line looks like prose: '{ln[:50]}...' (code = real or pseudo code with // comments; prose goes in desc)")
                    break
        if n["title"].rstrip().endswith("?") and is_top(nid):
            outs = [e for e in spec.edges if e["from"] == nid or (spec.parent.get(e["from"]) is not None and nid in spec.ancestors(e["from"]))]
            labelled = [e for e in outs if e.get("label")]
            exits = _as_list(r.get("exits"))
            body_txt = " ".join([flat(r.get("desc")), flat(r.get("code")), flat(r.get("exits"))])
            both_in_body = re.search(r"\belse\b|otherwise|\bfalse\b|\bno\b|->", body_txt, re.I) is not None
            if len(outs) + len(exits) < 2 and not both_in_body:
                out.append(f"{nid}: decision with {len(outs)} outgoing arrow(s) and {len(exits)} exit(s), and no else/false branch in its text. "
                           "Does the other outcome just end or fall through? Say so in an `exits` line or draw it")
            elif len(labelled) < len(outs):
                out.append(f"{nid}: decision with an unlabelled outgoing arrow")
    # the same reason or example pasted into several boxes is filler
    for lst, what in ((whys, "`why`"), (examples, "`example`")):
        for i, (a, ta) in enumerate(lst):
            for b, tb in lst[i + 1:]:
                if _jacc(_words(ta), _words(tb)) >= 0.55:
                    out.append(f"{a} and {b}: near-identical {what} text. Say it once, in the box that owns the value, and point to it from the other")
    if nowhy:
        out.append(f"(advisory) {len(nowhy)} box(es) hold a tunable value (threshold/delay/cap/margin) with no `why`: {', '.join(nowhy)}. "
                   "Only add a `why` if the code, a doc or your own reading gives a real reason (say 'my reading'). If none exists, "
                   "`\"why\": \"n/a\"` on a plumbing box is fine, or state 'no reason recorded' and add a red note. Never write filler to silence this line.")
    if unknown_whys:
        out.append(f"(info) {len(unknown_whys)} box(es) say the reason is unknown/unrecorded ({', '.join(unknown_whys[:8])}). That is honest and fine; "
                   "a red note with the open question helps the reviewer see it")
    for e in spec.edges:
        lab = (e.get("label") or "").strip().lower()
        stripped = re.sub(r"[\s:,.;()-]+", " ", OUTCOME_LEAD.sub("", lab)).strip() if lab else ""
        if lab in VAGUE_LABELS or (lab and not stripped and not OUTCOME_LEAD.match(lab)) or stripped in VAGUE_LABELS:
            out.append(f"edge {e['from']}->{e['to']}: label '{e['label']}' says nothing. Say what flows (type, unit) or which condition; "
                       "for a chained check write the outcome and what it carries ('False: voiced 0.10 s < 0.16 s, keep counting')")
    unl = [e for e in spec.edges if not e.get("label")]
    if spec.edges and len(unl) > 0.4 * len(spec.edges):
        out.append(f"{len(unl)} of {len(spec.edges)} arrows have no label. Label what flows or the condition on every arrow that is not an obvious next step")
    linked = {e["from"] for e in spec.edges} | {e["to"] for e in spec.edges}
    for nid, n in spec.nodes.items():
        if n.get("_section") or n.get("stub"):
            continue
        sub = [nid] + [k["id"] for k in _descendants(spec, n)]
        if not any(i in linked for i in sub) and is_top(nid) and not n.get("ledger"):
            out.append(f"{nid}: no arrow connects this box to the rest of the flow")
    # state lifecycle: a box whose state is set/reset elsewhere should have those arrows drawn
    life = re.compile(r"\b(reset|resets|cleared|zeroed|zeroes|set to|set by|sets)\b", re.I)
    setlab = re.compile(r"\b(sets?|resets?|clears?|cleared|zero(es|ed)?)\b|=\s*(true|false|0|nil)", re.I)
    lacking = []
    for nid, n in spec.nodes.items():
        if n.get("_section") or spec.kids(n) or n.get("stub") or n.get("_flag_duties"):
            continue
        st = flat(raw(n).get("state"))
        if life.search(st):
            ids = {nid, *spec.ancestors(nid)}
            if not any(setlab.search(e.get("label") or "") and (e["from"] in ids or e["to"] in ids) for e in spec.edges):
                lacking.append(nid)
    if lacking:
        out.append(f"state set/reset not drawn for {len(lacking)} box(es): {', '.join(lacking[:10])}. Their `state` says who sets or resets "
                   "a flag/counter, but no arrow touching them is labelled 'sets X = ...' / 'resets ...' / 'clears ...' and no `ledger` row names them. "
                   "Put the flag in a `ledger` box (one row per flag: sets / resets / reads = box ids), or draw a short arrow per set and per reset. "
                   "Do not draw a long arrow across the diagram for it")
    if not spec.notes:
        out.append("no red review notes at all. Open questions, unmeasured constants, doc-vs-code mismatches and risks belong here, not hidden")
    nodes = [n for n in spec.nodes.values() if not n.get("_section") and not n.get("stub")]
    if len(nodes) >= 10 and len(spec.notes) < len(nodes) / 8:
        out.append(f"only {len(spec.notes)} red note(s) for {len(nodes)} boxes. A careful read of this much code usually finds more open questions, guesses and doc-vs-code differences")
    if len(nodes) >= 6 and not any((raw(n).get("code")) for n in nodes):
        out.append("no box has `code`: add real or pseudo code with // comments for each decision and each stateful step")
    if len(nodes) >= 6 and not any((raw(n).get("example")) for n in nodes):
        out.append("no box has a worked `example`")
    return out


def _descendants(spec: Spec, n: dict) -> list[dict]:
    res = []
    for k in spec.kids(n):
        res.append(k)
        res.extend(_descendants(spec, k))
    return res


_UNIT = {"s": ("s", 1.0), "sec": ("s", 1.0), "secs": ("s", 1.0), "second": ("s", 1.0), "seconds": ("s", 1.0),
         "ms": ("s", 0.001), "khz": ("hz", 1000.0), "hz": ("hz", 1.0), "kb": ("b", 1000.0), "mb": ("b", 1e6),
         "db": ("db", 1.0), "dbfs": ("db", 1.0), "%": ("%", 1.0)}
_QTY = re.compile(r"(?<![\w.])(-?\d+(?:[.,]\d+)?)\s?(ms|seconds?|secs?|khz|hz|kb|mb|dbfs|db|s|%)(?![A-Za-z])", re.I)
_NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w])")
_KEYWORDS = {"if", "else", "let", "var", "guard", "return", "true", "false", "nil", "func", "case", "while", "for", "try", "throw", "throws", "await", "async"}


def _quantities(text: str) -> set:
    """Normalised (value, unit) pairs: '30.0 s', '30s', '30 sec' -> (30, 's'); '160ms' -> (0.16, 's')."""
    out = set()
    for m in _QTY.finditer(text):
        unit, k = _UNIT[m.group(2).lower()]
        out.add((round(float(m.group(1).replace(",", ".")) * k, 6), unit))
    return out


_TAG = re.compile(r"\[(show|skip)(?::\s*([^\]]*))?\]", re.I)
_FILE = re.compile(r"\b[\w-]+\.(?:swift|py|ts|tsx|js|md|json|yml|yaml|plist|h|m|kt|java|go|rs)\b")


def inventory_tokens(inv: str) -> tuple[dict[str, int], int, int]:
    """Facts the diagram must show. Default (unmarked lines): numbers with units, decimals and ALL_CAPS env vars: the
    values a reader needs. Private implementation names (camelCase identifiers, `backticked` code, file names) are NOT
    required unless the line (or the heading above it) is marked `[show]`. `[skip: reason]` drops a line (or a whole heading
    section). Returns (tokens, number of identifier-like tokens ignored, number of skipped lines)."""
    inv = re.sub(r"\b[A-Za-z]{2,8}:\d+(?:[-,]\d+)*", " ", inv)          # file:line references
    inv = re.sub(r"\(\s*[\w./-]+\.\w+:\d+[^)]*\)", " ", inv)
    inv = re.sub(r"\b20\d\d-\d\d-\d\d\b", " ", inv)                 # dates
    toks: dict[str, int] = {}
    ignored: set[str] = set()
    skipped = 0
    section_tag = None
    heads: list[tuple[int, str | None]] = []
    for line in inv.splitlines():
        m = _TAG.search(line)
        tag = m.group(1).lower() if m else None
        if line.lstrip().startswith("#"):
            lvl = len(line.lstrip()) - len(line.lstrip().lstrip("#"))
            heads = [h for h in heads if h[0] < lvl]
            heads.append((lvl, tag))
            section_tag = next((t for _, t in reversed(heads) if t), None)   # a sub-heading inherits [skip]/[show] of its parent
            continue
        tag = tag or section_tag
        if tag == "skip":
            skipped += 1 if line.strip() else 0
            continue
        line = _FILE.sub(" ", _TAG.sub(" ", line))
        idents: set[str] = set()
        for mm in re.finditer(r"`([^`\n]{2,60})`", line):
            t = mm.group(1).strip()
            if t.startswith(("(", ".", "\u2192")) or t.endswith((",", "/")) or "\u2192" in t or t.count(" ") > 6:
                continue
            idents.add(t)
        for mm in re.finditer(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b", line):
            idents.add(mm.group(0))
        for t in idents:
            if tag == "show":
                toks.setdefault(t, 0)
            elif not re.fullmatch(r"-?\d[\d.,]*\s?(?:ms|s|kHz|KB|dB|%)?", t):
                ignored.add(t)
        for mm in re.finditer(r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b|(?<![\w.])\d+(?:\.\d+)?\s?(?:ms|s|kHz|KB|dB|%)(?![\w])|\b0\.\d+\b", line):
            toks.setdefault(mm.group(0).strip(), 0)
        for mm in re.finditer(r"`(-?\d[\d.,]*\s?(?:ms|s|kHz|KB|dB|%)?)`", line):
            toks.setdefault(mm.group(1).strip(), 0)
    ignored -= set(toks)
    return toks, len(ignored), skipped


def coverage(spec: Spec, inventory_path: str, elements: list[dict]) -> list[str]:
    """Which concrete facts of the inventory never appear in the diagram? Matching is normalised: '30.0 s' = '30 s' = '30s';
    '160ms' = '0.16 s'; '0.50' = '0.5'; a code expression counts as present when all of its identifiers are present.
    See `inventory_tokens` for what is required (numbers, env vars, and anything on a `[show]` line)."""
    toks, n_ign, n_skip = inventory_tokens(Path(inventory_path).read_text())
    spec._cov_info = (n_ign, n_skip)
    blob = " ".join(e.get("text", "") for e in elements if e["type"] == "text").lower()
    blob_n = re.sub(r"\s+", "", blob)
    blob_q = _quantities(blob)
    blob_nums = {round(float(x), 6) for x in _NUM.findall(blob)}
    blob_ids = set(re.findall(r"[a-z_][a-z0-9_]{2,}", blob))
    missing = []
    for t in toks:
        key = re.sub(r"\s+", "", t.lower())
        if len(key) < 2 or key in blob_n:
            continue
        qs = _quantities(t)
        if qs and qs <= blob_q:
            continue
        if not qs and _NUM.fullmatch(t) and round(float(t), 6) in blob_nums:
            continue
        idents = {w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", t)} - _KEYWORDS
        if idents and not qs and re.search(r"[^\w.]", t) and idents <= blob_ids:   # code expression: all identifiers present
            continue
        missing.append(t)
    return missing


def coverage_lines(inventory_path: str, elements: list[dict], limit: int = 30) -> list[str]:
    """Inventory bullets/lines whose content words mostly do not occur in the diagram: facts stated in prose
    that no token check can see. Rough: a hint where to look, not a verdict."""
    blob = " ".join(e.get("text", "") for e in elements if e["type"] == "text").lower()
    have = set(re.findall(r"[a-z][a-z0-9_]{4,}", blob))
    out = []
    section_tag = None
    heads: list[tuple[int, str | None]] = []
    for raw_ in Path(inventory_path).read_text().splitlines():
        ln = raw_.strip()
        m = _TAG.search(ln)
        if ln.startswith("#"):
            lvl = len(ln) - len(ln.lstrip("#"))
            heads = [h for h in heads if h[0] < lvl]
            heads.append((lvl, m.group(1).lower() if m else None))
            section_tag = next((t for _, t in reversed(heads) if t), None)
            continue
        if ((m.group(1).lower() if m else None) or section_tag) == "skip":
            continue
        ln = _TAG.sub("", ln).strip()
        if not re.match(r"([-*]|\d+[.)])\s", ln) or len(ln) < 50:
            continue
        words = {w for w in re.findall(r"[a-z][a-z0-9_]{4,}", ln.lower()) if w not in STOPWORDS}
        if len(words) >= 5 and len(words & have) / len(words) < 0.4:
            out.append(ln if len(ln) <= 150 else ln[:147] + "...")
    return out[:limit]


# ---------------------------------------------------------------- size budget
# Calibrated on a hand-made reference: one section of ~25 boxes (with nested parts), ~30 arrows (median ~300 px,
# a few ~1300 px), about 6,000 characters of text, drawn about 2.4 : 1. Depth lives INSIDE boxes, not in more boxes.
BUDGET_BOXES = 36        # leaf + nested boxes, connector pills excluded
BUDGET_PER_SECTION = 14
BUDGET_ARROWS_PER_BOX = 1.3
BUDGET_ARROWS = 45
BUDGET_LONG = 1500       # px; arrows longer than this are "long"
BUDGET_LONG_COUNT = 4


def budget_lint(spec: Spec, elements: list[dict]) -> list[str]:
    out = []
    boxes = [n for n in spec.nodes.values() if not n.get("_section") and not n.get("stub")]
    leafs = [n for n in boxes if not spec.kids(n)]
    arrows = [e for e in spec.edges]
    real = [e for e in arrows if not (spec.nodes[e["from"]].get("stub") or spec.nodes[e["to"]].get("stub"))] 
    n_arrows = len(arrows)
    stubs = sum(1 for n in spec.nodes.values() if n.get("stub"))
    if len(boxes) > BUDGET_BOXES:
        out.append(f"{len(boxes)} boxes ({len(leafs)} leaf) is over the budget of {BUDGET_BOXES}. Over-decomposition makes a wall nobody can follow. "
                   "Merge: a chain of guards/checks becomes ONE box whose `code` lists the checks in order and whose `exits` list what each failing check does; "
                   "terminal outcomes (dropped, error, ignored, state set) become `exits`, not boxes; sibling stopwatches/flags become one box with a `ledger`. "
                   "If it is still too big, it is two diagrams: write a second flow.json for the second half and start it with an input box that names the hand-over.")
    for s_ in spec.sections:
        cnt = len([n for n in _descendants(spec, s_) if not n.get("stub")])
        if cnt > BUDGET_PER_SECTION and s_.get("layout") != "rows":   # a `rows` section is the one-big-frame style of the reference
            out.append(f"section '{s_['id']}' has {cnt} boxes (budget {BUDGET_PER_SECTION}): split the section by subsystem or merge boxes (see above)")
    if n_arrows > max(BUDGET_ARROWS, 0) or (boxes and len(real) > BUDGET_ARROWS_PER_BOX * len(boxes) + 4):
        out.append(f"{n_arrows} arrows for {len(boxes)} boxes (budget: at most {BUDGET_ARROWS} and about {BUDGET_ARROWS_PER_BOX} per box). "
                   "Not every relationship is an arrow: flag lifecycles go in a `ledger`, events/hand-overs that jump far use `\"stub\": true`, "
                   "'who reads this value' is a sentence in the box, not a line")
    setres = [e for e in spec.edges if re.search(r"\b(sets?|resets?|clears?|cleared)\b", e.get("label") or "", re.I)]
    if len(setres) > 6:
        out.append(f"{len(setres)} arrows are flag set/reset arrows. Put the flags in a `ledger` box (rows: flag, meaning, sets, resets, reads) and keep arrows for the data/decision path")
    terminals = [n for n in leafs if not any(e["from"] == n["id"] for e in spec.edges) and not n.get("ledger")]
    small = [t for t in terminals if len(t.get("desc", "")) < 500]   # a box with real content of its own is not a "terminal outcome"
    if len(leafs) >= 12 and len(small) > 0.25 * len(leafs):
        out.append(f"(info) {len(small)} of {len(leafs)} leaf boxes are short and have no outgoing arrow ({', '.join(t['id'] for t in small[:8])}). "
                   "If one is only an outcome of a check (a few lines, no reasoning of its own) it belongs in the deciding box's `exits`; "
                   "if it carries its own reasoning, a number or a rule, keep it as a box, do not merge it just to shorten the list")
    longs = []
    for el in elements:
        if el["type"] == "arrow":
            pts = el["points"]
            L = sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:]))
            if L > BUDGET_LONG:
                longs.append((L, el["id"]))
    if len(longs) > BUDGET_LONG_COUNT - 1:
        longs.sort(reverse=True)
        out.append(f"{len(longs)} arrows are longer than {BUDGET_LONG} px (the reference has about 3): "
                   + ", ".join(f"{i.split('_', 2)[-1]} {L:.0f}" for L, i in longs[:8])
                   + ". A reader cannot follow a line that long. Put the two boxes next to each other in the spec (rows = reading order), "
                   "fan one source out to neighbours instead of far boxes, or use `\"stub\": true`. Long arrows are fine when there are few of them; they are never fine as a bundle")
    accepted = sum(1 for e in spec.edges if e.get("accept"))
    if accepted > max(3, 0.08 * len(spec.edges)):
        out.append(f"{accepted} arrows carry `accept`: acceptance is for a rare, justified exception (at most ~8% of arrows), not a way to silence the check. Restructure")
    chars = sum(len(n.get("desc", "")) for n in boxes if not spec.kids(n))
    if boxes:
        out.append(f"(info) {len(boxes)} boxes, {n_arrows} arrows, {stubs} connector pills, {chars // max(len(leafs), 1)} text chars per leaf box")
    return out

def shape_report(spec: Spec, elements: list[dict]) -> list[str]:
    """Where the size comes from: page shape, per-frame fill, boxes that are tall strips, layout notes."""
    out = []
    rects = {e["id"][4:]: e for e in elements if e["type"] == "rectangle" and e["id"].startswith("box_")}
    live = [e for e in elements if e["type"] != "arrow"]
    if not live:
        return out
    W = max(e["x"] + e["width"] for e in live) - min(e["x"] for e in live)
    H = max(e["y"] + e["height"] for e in live) - min(e["y"] for e in live)
    out.append(f"page {W:.0f} x {H:.0f} px, {W / max(H, 1):.2f} : 1 (target about 1.5 : 1)")
    for sec in spec.sections:
        r = rects.get(sec["id"])
        if not r:
            continue
        leafs = [rects[k["id"]] for k in _descendants(spec, sec) if k["id"] in rects and not spec.kids(k)]
        fill = sum(x["width"] * x["height"] for x in leafs) / max(r["width"] * r["height"], 1)
        out.append(f"section '{sec['id']}': {r['width']:.0f} x {r['height']:.0f} px ({r['width'] / max(r['height'], 1):.2f} : 1), "
                   f"{len(leafs)} boxes, {fill:.0%} of the frame is boxes, layout {sec.get('layout') or spec.data.get('sectionLayout', 'flow')}")
    tall = [(k, r) for k, r in rects.items() if not spec.nodes[k].get("_section") and not spec.kids(spec.nodes[k])
            and r["height"] > 1.6 * r["width"] and r["height"] > 700]
    if tall:
        out.append("tall strip boxes (height > 1.6 x width): " + ", ".join(f"{k} ({r['width']:.0f} x {r['height']:.0f})" for k, r in tall[:8])
                   + ". Give them `columns: 2` or `3`, or a larger `wrap`")
    out.extend(spec.layout_notes)
    return out


# ---------------------------------------------------------------- style check
def check(elements: list[dict]) -> list[str]:
    errs = []
    ids = {e["id"] for e in elements if not e.get("isDeleted")}
    for el in elements:
        if el.get("isDeleted"):
            continue
        t, i = el["type"], el["id"]
        if el.get("roughness", 0) != 0:
            errs.append(f"{i}: roughness {el['roughness']} (must be 0 — no sloppiness)")
        if el.get("strokeColor") not in (INK, RED):
            errs.append(f"{i}: strokeColor {el.get('strokeColor')} (only {INK}, or {RED} for review notes)")
        if el.get("backgroundColor") not in ("transparent", None):
            errs.append(f"{i}: has a fill {el.get('backgroundColor')} (boxes are unfilled)")
        if t == "text" and el.get("fontFamily") != FONT:
            errs.append(f"{i}: fontFamily {el.get('fontFamily')} (must be 6 = Nunito)")
        if t == "rectangle":
            if (el.get("roundness") or {}).get("type") != 3:
                errs.append(f"{i}: rectangle without rounded corners")
            if el.get("strokeWidth") != 2:
                errs.append(f"{i}: strokeWidth {el.get('strokeWidth')} (must be 2)")
        if t == "arrow":
            if not el.get("elbowed"):
                errs.append(f"{i}: arrow is not an elbow arrow")
            if el.get("startArrowhead") is not None or el.get("endArrowhead") != "arrow":
                errs.append(f"{i}: arrowheads must be start=None, end='arrow'")
            for k in ("startBinding", "endBinding"):
                bd = el.get(k)
                if not bd or bd.get("elementId") not in ids:
                    errs.append(f"{i}: {k} missing — arrows must be attached to boxes at both ends")
        if t in ("ellipse", "diamond"):
            errs.append(f"{i}: {t} used — decisions are rectangles titled as a question")
    return errs


_ACCEPTABLE = re.compile(r"px long|along the border|on top of each other")


def split_accepted(warns: list[str], spec: Spec) -> tuple[list[str], list[str]]:
    """Warnings about one arrow's length / detour / hugging a border / sharing a lane may be accepted on purpose
    with `"accept": "reason"` on the edge. Arrows through boxes or text, overlapping labels and text never can."""
    ok = {i: e["accept"] for i, e in enumerate(spec.edges) if e.get("accept")}
    keep, acc = [], []
    for w in warns:
        m = re.match(r"arrow_(\d+)_", w)
        ids = [int(x) for x in re.findall(r"arrow_(\d+)_", w)]
        if ids and _ACCEPTABLE.search(w) and all(i in ok for i in ids):
            acc.append(f"{w}  [accepted: {ok[ids[0]]}]")
        else:
            keep.append(w)
    return keep, acc


def group_long_arrows(warns: list[str]) -> list[str]:
    """Many 'arrow is N px long' lines say one thing: this layout needs restructuring. Show a summary first."""
    long_ = [w for w in warns if "px long" in w]
    if len(long_) <= 3:
        return warns
    rest = [w for w in warns if "px long" not in w]
    names = ", ".join(w.split(":")[0].split("_", 2)[-1] for w in long_[:12])
    summary = (f"{len(long_)} arrows are longer than 1400 px ({names}{', ...' if len(long_) > 12 else ''}). Do not fight them one by one: "
               "for a far-apart link that must exist use a connector stub (`\"stub\": true` on the edge: two short arrows through named pills), "
               "for state use a `ledger` box, for the rest merge the boxes or move them into the same section. A sensible diagram has at most a handful of long arrows; "
               "a justified one gets `\"accept\": \"reason\"`.")
    return [summary] + long_[:3] + [f"... and {len(long_) - 3} more long arrows"] + rest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?", help="flow spec JSON")
    ap.add_argument("-o", "--out", help="output .excalidraw path (default: next to spec)")
    ap.add_argument("--copy", action="store_true", help="also copy elements to the macOS clipboard for pasting")
    ap.add_argument("--below", metavar="SCENE", help="place the diagram below the existing elements of this .excalidraw/.json scene (left-aligned, 400px gap); the scene itself is not modified")
    ap.add_argument("--coverage", metavar="INVENTORY.md", help="after building, list concrete facts (numbers with units, identifiers, env vars, `backticked` terms) of the inventory that appear nowhere in the diagram")
    ap.add_argument("--check", metavar="FILE", help="only check an existing .excalidraw file against the style rules")
    args = ap.parse_args()

    if args.check:
        data = json.loads(Path(args.check).read_text())
        errs = check(data.get("elements", []))
        print("\n".join(errs) if errs else "OK — follows the style rules")
        sys.exit(1 if errs else 0)
    if not args.spec:
        ap.error("spec is required")

    spec_path = Path(args.spec)
    data = json.loads(spec_path.read_text())
    elements, spec = build(data, with_spec=True)
    errs = check(elements)
    if errs:
        print("internal style check failed:\n" + "\n".join(errs), file=sys.stderr)
        sys.exit(2)
    warns, accepted_ = split_accepted(lint(elements), spec)
    if accepted_:
        print("accepted layout items (explicit `accept` on the edge; each needs a reader-facing reason):\n  " + "\n  ".join(accepted_))
    if warns:
        print(f"layout warnings: {len(warns)} (fix the spec, then rebuild):\n  " + "\n  ".join(group_long_arrows(warns)))
    else:
        print("layout warnings: 0 (no arrow through a box, text or label; no overlaps; page size ok)")
    shp = shape_report(spec, elements)
    if shp:
        print("shape (info):\n  " + "\n  ".join(shp))
    bud = budget_lint(spec, elements)
    if bud:
        print("budget (size and decomposition; fix before polishing anything else):\n  " + "\n  ".join(bud))
    gaps = depth_lint(spec)
    if gaps:
        print("depth hints (advisory: a hint is a question to answer from the code, never a reason to add filler; \"n/a\" is a valid answer):\n  " + "\n  ".join(gaps))
    if args.coverage:
        miss = coverage(spec, args.coverage, elements)
        print(f"coverage vs {args.coverage}: {len(miss)} fact token(s) from the inventory appear nowhere in the diagram:" if miss
              else f"coverage vs {args.coverage}: every number/identifier of the inventory appears in the diagram")
        if miss:
            print("  " + "; ".join(miss))
            print("  (each is either a hidden fact to add, or irrelevant: mark its inventory line `[skip: reason]` and rebuild)")
        n_ign, n_skip = getattr(spec, "_cov_info", (0, 0))
        if n_ign or n_skip:
            print(f"  ({n_ign} private identifier/file names in unmarked lines are not required; {n_skip} line(s) marked [skip]. "
                  "Mark an inventory line `[show]` to require its identifiers)")
        prose = coverage_lines(args.coverage, elements)
        if prose:
            print(f"inventory lines whose words mostly do not occur in the diagram ({len(prose)} shown): check each is drawn, or say why not")
            print("  - " + "\n  - ".join(prose))
    if args.below:
        scene = json.loads(Path(args.below).read_text())
        live = [e for e in scene.get("elements", []) if not e.get("isDeleted")]
        sx = min(e["x"] for e in live)
        sy = max(e["y"] + e.get("height", 0) for e in live) + 400
        mx = min(e["x"] for e in elements); my = min(e["y"] for e in elements)
        for e in elements:
            e["x"] = round(e["x"] - mx + sx, 2); e["y"] = round(e["y"] - my + sy, 2)
        print(f"placed below existing scene at x={sx:.0f}, y={sy:.0f}")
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
    if args.copy:
        clip = json.dumps({"type": "excalidraw/clipboard", "elements": elements, "files": {}})
        subprocess.run(["pbcopy"], input=clip.encode(), check=True)
        print("copied to clipboard — click on the Excalidraw canvas and press Cmd+V")


if __name__ == "__main__":
    main()
