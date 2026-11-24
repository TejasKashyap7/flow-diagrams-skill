#!/usr/bin/env python3
"""tree.py — the shared state for growing a flow diagram block by block.

Agents never edit the spec by hand: they add one block at a time, connect it, record the
open ends they meet, and ask for a rebuild plus a close-up look at what they just added.
This file owns the state (file-locked, atomically written), turns it into a normal
`tree.flow.json` for `build_flow.py`, and runs build + crop render.

Commands (all take --dir D, default the current folder):
  init --section NAME [--story-name Tejas:] [--depth-cap 6]
  status [--json]                 boxes, edges, open ends, claims
  has KEY                         the box id that owns a function key, or "none"
  box ID                          one box as JSON
  add-block [--json FILE|-] ...   fields: title, functions[], desc, story, code, example,
                                  why, exits, parts[], side, anchor, branch, step, open_in, open_out
  update-block ID [--json FILE|-]  fix a block after looking (title, desc, story, side, anchor,
                                  parts, rank, row, ...; null removes a field)
  remove-block ID                  take out a replaced block with its arrows
  remove-edge FROM TO              take out a wrong arrow
  config [--aspect A] [--story-name N]  change the canvas shape after init
  add-edge FROM TO --style solid|dotted|dashed [--label T] [--condition T]
  leaf --anchor BOX --title T --line L [--label T] [--side above]
  open-end --box BOX --kind in|out --note T [--hint WHERE]
  claim END --agent NAME
  close-end END (--link BOX | --leaf LEAFID | --reason TEXT)
  build [--look BOX] [--tiles] [--scale S]
  ends [--json]                   only the open ends (what a coordinator hands out)

Exit codes: 0 ok, 2 refused (a rule said no — the message says what to do instead), 1 error.
"""
from __future__ import annotations

import argparse, fcntl, hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent


def _python():
    """The interpreter that can import playwright (needed only for rendering)."""
    for p in ["/opt/homebrew/bin/python3", "/opt/homebrew/Caskroom/miniconda/base/bin/python3",
              sys.executable]:
        if p and os.path.isfile(p):
            try:
                if subprocess.run([p, "-c", "import playwright"], capture_output=True).returncode == 0:
                    return p
            except Exception:
                pass
    return sys.executable


PY = _python()


class Refused(SystemExit):
    def __init__(self, msg):
        print(f"REFUSED: {msg}", file=sys.stderr)
        super().__init__(2)


class Ctx:
    def __init__(self, d: str):
        self.dir = Path(d).resolve()
        self.state_path = self.dir / "tree.state.json"
        self.lock_path = self.dir / "tree.state.lock"
        self.spec_path = self.dir / "tree.flow.json"
        self.out_path = self.dir / "tree.excalidraw"
        self._fh = None
        self.state = None

    def __enter__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.lock_path, "a+")
        fcntl.flock(self._fh, fcntl.LOCK_EX)
        if self.state_path.is_file():
            self.state = json.loads(self.state_path.read_text())
        return self

    def __exit__(self, *a):
        fcntl.flock(self._fh, fcntl.LOCK_UN)
        self._fh.close()

    def require(self):
        if not self.state:
            raise Refused("no tree here yet — run: tree.py init --section NAME")
        return self.state

    def save(self):
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.state, indent=1, sort_keys=True))
        os.replace(tmp, self.state_path)


def slug(title: str, taken: set[str]) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (title or "box").lower()).strip("_")[:40] or "box"
    if s not in taken:
        return s
    i = 2
    while f"{s}_{i}" in taken:
        i += 1
    return f"{s}_{i}"


def norm(key: str) -> str:
    return re.sub(r"\s+", "", str(key)).lower()


def find_fn(s, key):
    k = norm(key)
    for bid, b in s["boxes"].items():
        if any(norm(f) == k for f in b.get("functions") or []):
            return bid
    return None


def open_counts(s):
    ends = s["ends"].values()
    return (sum(1 for e in ends if e["state"] == "open"),
            sum(1 for e in ends if e["state"] == "claimed"))


def spec_of(s) -> dict:
    """State -> an ordinary flow spec for build_flow.py."""
    nodes, edges = [], []
    for bid, b in s["boxes"].items():
        n = {"id": bid, "title": b["title"]}
        body = b.get("desc") or ""
        if b.get("leaf"):
            n["leaf"] = True
            n["desc"] = b.get("line") or body
        elif body:
            n["desc"] = body
        for k in ("story", "code", "example", "why", "exits", "side", "anchor", "rank", "row"):
            if b.get(k) is not None and b.get(k) != "":
                n[k] = b[k]
        if b.get("parts"):
            n["children"] = [{"id": f"{bid}__{i}", "title": p.get("title") or f"part {i+1}",
                              "desc": p.get("desc") or "", "dashed": True,
                              **({"story": p["story"]} if p.get("story") else {})}
                             for i, p in enumerate(b["parts"])]
        if b.get("open_in"):
            n["openIn"] = list(b["open_in"])
        if b.get("open_out"):
            n["openOut"] = list(b["open_out"])
        nodes.append(n)
    for e in s["edges"]:
        ed = {"from": e["from"], "to": e["to"]}
        for k in ("label", "style", "condition", "via"):
            if e.get(k):
                ed[k] = e[k]
        edges.append(ed)
    return {"sections": [{"id": "main", "title": s["section"], "nodes": nodes}],
            "edges": edges, "storyName": s.get("storyName") or "Tejas:",
            "aspect": s.get("aspect") or 2.4}


def cmd_init(a):
    with Ctx(a.dir) as c:
        if c.state:
            print(f"init: already initialised ({c.state['section']})")
            return
        c.state = {"section": a.section, "storyName": a.story_name, "depthCap": a.depth_cap,
                   "aspect": a.aspect, "boxes": {}, "edges": [], "ends": {}, "agents": {},
                   "seq": 0, "created": time.strftime("%Y-%m-%d %H:%M")}
        c.save()
        print(f"init: '{a.section}' in {c.dir}")


def cmd_status(a):
    with Ctx(a.dir) as c:
        if not c.state:
            print("status: no tree yet")
            return
        s = c.state
        o, cl = open_counts(s)
        if a.json:
            print(json.dumps({"section": s["section"], "boxes": len(s["boxes"]),
                              "edges": len(s["edges"]), "open": o, "claimed": cl,
                              "ends": s["ends"], "agents": s["agents"]}, indent=1))
            return
        # duplicate functions (should not happen; shown if state was edited by hand)
        seen, dup = {}, []
        for bid, b in s["boxes"].items():
            for f in b.get("functions") or []:
                if norm(f) in seen:
                    dup.append(f"{f}: {seen[norm(f)]} + {bid}")
                seen[norm(f)] = bid
        print(f"{s['section']}: {len(s['boxes'])} boxes, {len(s['edges'])} edges, "
              f"open ends {o}, claimed {cl}")
        for eid, e in s["ends"].items():
            if e["state"] != "closed":
                print(f"  {eid} [{e['kind']}] at {e['box']} ({e['state']}): {e['note']}"
                      + (f"  hint: {e['hint']}" if e.get("hint") else ""))
        for d in dup:
            print(f"  DUPLICATE FUNCTION {d}")
        if s.get("agents"):
            print("  agents: " + ", ".join(f"{k} ({v.get('role','?')})" for k, v in s["agents"].items()))


def cmd_has(a):
    with Ctx(a.dir) as c:
        s = c.require()
        print(find_fn(s, a.key) or "none")


def cmd_box(a):
    with Ctx(a.dir) as c:
        s = c.require()
        if a.id not in s["boxes"]:
            raise Refused(f"no box '{a.id}'")
        print(json.dumps(s["boxes"][a.id], indent=1))


def cmd_add_block(a):
    raw = sys.stdin.read() if (a.json in (None, "-")) else Path(a.json).read_text()
    try:
        b = json.loads(raw)
    except Exception as e:
        raise Refused(f"block JSON did not parse: {e}")
    if not b.get("title"):
        raise Refused("a block needs a 'title' (the short heading)")
    with Ctx(a.dir) as c:
        s = c.require()
        bid = b.get("id") or slug(b["title"], set(s["boxes"]))
        if bid in s["boxes"]:
            raise Refused(f"box id '{bid}' already exists — pick another id or add an edge to it")
        owning = [(f, find_fn(s, f)) for f in b.get("functions") or []]
        owned = [(f, who) for f, who in owning if who]
        if owned:
            f, who = owned[0]
            raise Refused(f"function '{f}' is already drawn in box '{who}' — do not draw it twice; "
                          f"add the arrow to '{who}' instead (tree.py add-edge ... {who})")
        step = b.get("step")
        if step is not None and s.get("depthCap") and int(step) > int(s["depthCap"]):
            raise Refused(f"step {step} is past the depth cap {s['depthCap']} — stop the trace here "
                          "with a leaf box that says where to continue (tree.py leaf ...)")
        if b.get("leaf") and (b.get("parts") or b.get("story")):
            raise Refused("a leaf box carries one line and no parts or story")
        if b.get("side") and b["side"] not in ("above", "below", "auto"):
            raise Refused("side must be above, below or auto")
        if b.get("anchor") and b["anchor"] not in s["boxes"]:
            raise Refused(f"anchor '{b['anchor']}' is not a box")
        s["boxes"][bid] = {"id": bid, "title": b["title"],
                           "functions": [str(f) for f in b.get("functions") or []],
                           **{k: b[k] for k in ("desc", "story", "code", "example", "why", "exits",
                                                "parts", "side", "anchor", "leaf", "line", "branch",
                                                "rank", "row")
                              if b.get(k) is not None},
                           "open_in": [str(x) for x in b.get("open_in") or []],
                           "open_out": [str(x) for x in b.get("open_out") or []],
                           "step": step, "agent": a.agent or "", "added": time.strftime("%H:%M:%S")}
        for note in b.get("open_in") or []:
            _end(s, bid, "in", str(note), b.get("hint") or "")
        for note in b.get("open_out") or []:
            _end(s, bid, "out", str(note), b.get("hint") or "")
        c.save()
        o, _ = open_counts(s)
        print(f"added {bid}" + (f" (functions: {', '.join(s['boxes'][bid]['functions'])})"
                               if s['boxes'][bid]['functions'] else "")
              + f" | boxes {len(s['boxes'])} | open ends {o}")


EDITABLE = ("title", "desc", "story", "code", "example", "why", "exits", "parts", "side", "anchor",
            "line", "rank", "row")


def cmd_update_block(a):
    """Fix a block after looking at it: merge the given fields (null removes one)."""
    raw = sys.stdin.read() if (a.json in (None, "-")) else Path(a.json).read_text()
    try:
        b = json.loads(raw)
    except Exception as e:
        raise Refused(f"block JSON did not parse: {e}")
    bad = [k for k in b if k not in EDITABLE]
    if bad:
        raise Refused(f"cannot change {bad} with update-block (functions/ids are fixed: add a new "
                      f"block instead). Editable: {', '.join(EDITABLE)}")
    with Ctx(a.dir) as c:
        s = c.require()
        if a.id not in s["boxes"]:
            raise Refused(f"no box '{a.id}'")
        if b.get("side") and b["side"] not in ("above", "below", "auto"):
            raise Refused("side must be above, below or auto")
        if b.get("anchor") and b["anchor"] not in s["boxes"]:
            raise Refused(f"anchor '{b['anchor']}' is not a box")
        box = s["boxes"][a.id]
        if box.get("leaf") and (b.get("parts") or b.get("story")):
            raise Refused("a leaf box carries one line and no parts or story")
        for k, v in b.items():
            if v is None:
                box.pop(k, None)
            else:
                box[k] = v
        c.save()
        print(f"updated {a.id}: {', '.join(b)}")


def cmd_remove_block(a):
    """Take out a block that a redesign replaced: the box, its arrows and its open ends."""
    with Ctx(a.dir) as c:
        s = c.require()
        if a.id not in s["boxes"]:
            raise Refused(f"no box '{a.id}'")
        anchored = [b for b, x in s["boxes"].items() if x.get("anchor") == a.id]
        if anchored:
            raise Refused(f"boxes {anchored} hang off '{a.id}' — remove or re-anchor them first")
        del s["boxes"][a.id]
        s["edges"] = [e for e in s["edges"] if a.id not in (e["from"], e["to"])]
        s["ends"] = {k: v for k, v in s["ends"].items() if v["box"] != a.id}
        c.save()
        print(f"removed block {a.id} (and its arrows)")


def cmd_remove_edge(a):
    with Ctx(a.dir) as c:
        s = c.require()
        n = len(s["edges"])
        s["edges"] = [x for x in s["edges"] if not (x["from"] == a.frm and x["to"] == a.to)]
        if len(s["edges"]) == n:
            raise Refused(f"no edge {a.frm} -> {a.to}")
        c.save()
        print(f"removed edge {a.frm} -> {a.to}")


def cmd_config(a):
    with Ctx(a.dir) as c:
        s = c.require()
        if a.aspect is not None:
            s["aspect"] = a.aspect
        if a.story_name:
            s["storyName"] = a.story_name
        c.save()
        print(f"config: aspect {s.get('aspect')}, story name {s.get('storyName')}")


def _end(s, box, kind, note, hint=""):
    s["seq"] = int(s.get("seq", 0)) + 1
    eid = f"e{s['seq']}"
    s["ends"][eid] = {"id": eid, "box": box, "kind": kind, "note": note, "hint": hint,
                      "state": "open", "agent": "", "closed": ""}
    key = "open_in" if kind == "in" else "open_out"
    s["boxes"][box].setdefault(key, []).append(note)
    return eid


def cmd_add_edge(a):
    with Ctx(a.dir) as c:
        s = c.require()
        for k in (a.frm, a.to):
            if k not in s["boxes"]:
                raise Refused(f"no box '{k}'")
        if a.frm == a.to:
            raise Refused("an edge needs two different boxes")
        if a.style not in ("solid", "dotted", "dashed"):
            raise Refused("style must be solid, dotted or dashed")
        if a.style == "dotted" and not (a.condition or "").strip():
            raise Refused("a dotted arrow means 'only one of these runs' — give the condition "
                          "that picks it (--condition \"t < 30 s\"); use a solid arrow when the "
                          "output really goes to both boxes")
        for e in s["edges"]:
            if e["from"] == a.frm and e["to"] == a.to:
                raise Refused(f"edge {a.frm} -> {a.to} already exists")
        if a.via and a.via not in ("above", "below"):
            raise Refused("via must be above or below")
        s["edges"].append({"from": a.frm, "to": a.to, "style": a.style,
                           **({"label": a.label} if a.label else {}),
                           **({"condition": a.condition} if a.condition else {}),
                           **({"via": a.via} if a.via else {})})
        c.save()
        print(f"edge {a.frm} -> {a.to} ({a.style})")


def cmd_leaf(a):
    with Ctx(a.dir) as c:
        s = c.require()
        if a.anchor not in s["boxes"]:
            raise Refused(f"no box '{a.anchor}' to hang the leaf on")
        lid = slug(a.title, set(s["boxes"]))
        s["boxes"][lid] = {"id": lid, "title": a.title, "functions": [], "leaf": True,
                           "line": a.line, "side": a.side, "anchor": a.anchor,
                           "open_in": [], "open_out": [], "step": None,
                           "agent": a.agent or "", "added": time.strftime("%H:%M:%S")}
        # A leaf ABOVE is a producer (leaf -> box). A leaf BELOW is an end point the box feeds
        # (box -> leaf). It used to always draw leaf -> box, so an "Exam replies" end point
        # below a "Send" box got its arrow backwards (2026-11-24 run).
        frm, to = (a.anchor, lid) if a.side == "below" else (lid, a.anchor)
        s["edges"].append({"from": frm, "to": to, "style": "solid",
                           **({"label": a.label} if a.label else {})})
        c.save()
        print(f"leaf {lid} -> {a.anchor}")


def cmd_open_end(a):
    with Ctx(a.dir) as c:
        s = c.require()
        if a.box not in s["boxes"]:
            raise Refused(f"no box '{a.box}'")
        eid = _end(s, a.box, a.kind, a.note, a.hint or "")
        c.save()
        o, _ = open_counts(s)
        print(f"open end {eid} ({a.kind}) at {a.box}: {a.note} | open ends {o}")


def cmd_claim(a):
    with Ctx(a.dir) as c:
        s = c.require()
        e = s["ends"].get(a.end)
        if not e:
            raise Refused(f"no open end '{a.end}'")
        if e["state"] != "open":
            raise Refused(f"{a.end} is already {e['state']}"
                          + (f" by {e['agent']}" if e.get("agent") else ""))
        e["state"], e["agent"] = "claimed", a.agent
        s["agents"][a.agent] = {"role": a.role or "branch", "claimed": a.end,
                                "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        c.save()
        print(f"claimed {a.end} by {a.agent}: {e['note']} (box {e['box']}, {e['kind']})"
              + (f" hint: {e['hint']}" if e.get("hint") else ""))


def cmd_close_end(a):
    with Ctx(a.dir) as c:
        s = c.require()
        e = s["ends"].get(a.end)
        if not e:
            raise Refused(f"no open end '{a.end}'")
        if e["state"] == "closed":
            raise Refused(f"{a.end} is already closed")
        box = s["boxes"][e["box"]]
        key = "open_in" if e["kind"] == "in" else "open_out"

        def _link(other):
            # An IN end is fed by the linked box (other -> box); an OUT end feeds it (box -> other).
            src, dst = (other, e["box"]) if e["kind"] == "in" else (e["box"], other)
            # Bug (selftest): the agent normally draws the real arrow when it adds the producer
            # block, then closes the end with --link; appending blindly made a second arrow
            # between the same two boxes, and the two labels landed on top of each other. An
            # existing edge between the same boxes IS the connection — just close the end.
            if any(x["from"] == src and x["to"] == dst for x in s["edges"]):
                print(f"note: {src} -> {dst} already drawn; closing the end only")
                return
            s["edges"].append({"from": src, "to": dst, "style": "solid", "label": e["note"]})

        if a.link:
            if a.link not in s["boxes"]:
                raise Refused(f"no box '{a.link}' to link")
            if a.link == e["box"]:
                raise Refused("cannot link a box to itself")
            _link(a.link)
        elif a.leaf:
            if a.leaf not in s["boxes"] or not s["boxes"][a.leaf].get("leaf"):
                raise Refused(f"'{a.leaf}' is not a leaf box")
            _link(a.leaf)
        elif not a.reason:
            raise Refused("close with --link BOX, --leaf LEAF, or --reason TEXT explaining why "
                          "nothing connects here")
        if e["note"] in box.get(key, []):
            box[key].remove(e["note"])
        e["state"], e["closed"] = "closed", a.link or a.leaf or f"reason: {a.reason}"
        c.save()
        o, _ = open_counts(s)
        print(f"closed {a.end} ({e['closed']}) | open ends {o}")


def cmd_ends(a):
    with Ctx(a.dir) as c:
        s = c.require()
        rows = [e for e in s["ends"].values() if e["state"] != "closed"]
        if a.json:
            print(json.dumps(rows, indent=1))
            return
        if not rows:
            print("no open ends")
        for e in rows:
            print(f"{e['id']}\t{e['state']}\t{e['kind']}\t{e['box']}\t{e['note']}"
                  + (f"\thint: {e['hint']}" if e.get("hint") else ""))


def _box_bbox(exc: Path, box_id: str, margin: float = 420.0):
    els = [e for e in json.loads(exc.read_text())["elements"] if not e.get("isDeleted")]
    hit = [e for e in els if e["id"] in (f"box_{box_id}", f"title_{box_id}")]
    if not hit:
        return None
    x0 = min(e["x"] for e in hit); y0 = min(e["y"] for e in hit)
    x1 = max(e["x"] + abs(e.get("width", 0)) for e in hit)
    y1 = max(e["y"] + abs(e.get("height", 0)) for e in hit)
    xs = [e["x"] for e in els]; ys = [e["y"] for e in els]
    cx0 = min(xs); cy0 = min(ys)
    cx1 = max(e["x"] + abs(e.get("width", 0)) for e in els)
    cy1 = max(e["y"] + abs(e.get("height", 0)) for e in els)
    return (max(cx0, x0 - margin), max(cy0, y0 - margin),
            min(cx1, x1 + margin) - max(cx0, x0 - margin),
            min(cy1, y1 + margin) - max(cy0, y0 - margin))


def cmd_build(a):
    with Ctx(a.dir) as c:
        s = c.require()
        c.spec_path.write_text(json.dumps(spec_of(s), indent=1))
        r = subprocess.run([PY, "-I", str(HERE / "build_flow.py"), str(c.spec_path),
                            "-o", str(c.out_path)], capture_output=True, text=True)
        out = (r.stdout or "") + (r.stderr or "")
        if r.returncode != 0:
            print(out.strip()[-2000:], file=sys.stderr)
            raise SystemExit(1)
        warn = next((l for l in out.splitlines() if l.startswith("layout warnings")), "layout warnings: ?")
        o, cl = open_counts(s)
        print(f"built {c.out_path.name} | boxes {len(s['boxes'])}, arrows {len(s['edges'])} | "
              f"{warn} | open ends {o} open, {cl} claimed")
        for l in out.splitlines():
            if l.startswith("  ") or l.startswith("boxes with story"):
                print(l)
        if a.look:
            if a.look not in s["boxes"]:
                raise Refused(f"no box '{a.look}' to look at")
            bb = _box_bbox(c.out_path, a.look)
            if not bb:
                print(f"look: box '{a.look}' is inside a nested part; render whole: "
                      f"{c.out_path.name}", file=sys.stderr)
                return
            lookdir = c.dir / "look"
            lookdir.mkdir(exist_ok=True)
            png = lookdir / f"{a.look}.png"
            rr = subprocess.run([PY, "-I", str(HERE / "render_flow.py"), str(c.out_path),
                                 "-o", str(png), "--crop", *[f"{v:.0f}" for v in bb],
                                 "--scale", str(a.scale)], capture_output=True, text=True)
            if rr.returncode != 0:
                print((rr.stdout + rr.stderr).strip()[-800:], file=sys.stderr)
                raise SystemExit(1)
            print(f"look: {png}  <- read this image now, then fix the block or move on")
        if a.tiles:
            rr = subprocess.run([PY, "-I", str(HERE / "render_flow.py"), str(c.out_path),
                                 "-o", str(c.dir / "tree.png"), "--tiles"], capture_output=True, text=True)
            print((rr.stdout or rr.stderr).strip().splitlines()[-1] if (rr.stdout or rr.stderr) else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=".", help="the run folder holding the tree state")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init"); p.add_argument("--section", required=True)
    p.add_argument("--story-name", default="Tejas:"); p.add_argument("--depth-cap", type=int, default=6)
    p.add_argument("--aspect", type=float, default=2.4); p.set_defaults(f=cmd_init)

    p = sub.add_parser("status"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_status)
    p = sub.add_parser("ends"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_ends)
    p = sub.add_parser("has"); p.add_argument("key"); p.set_defaults(f=cmd_has)
    p = sub.add_parser("box"); p.add_argument("id"); p.set_defaults(f=cmd_box)

    p = sub.add_parser("add-block"); p.add_argument("--json", default="-")
    p.add_argument("--agent", default=""); p.set_defaults(f=cmd_add_block)

    p = sub.add_parser("update-block"); p.add_argument("id"); p.add_argument("--json", default="-")
    p.set_defaults(f=cmd_update_block)

    p = sub.add_parser("remove-block"); p.add_argument("id"); p.set_defaults(f=cmd_remove_block)

    p = sub.add_parser("remove-edge"); p.add_argument("frm"); p.add_argument("to")
    p.set_defaults(f=cmd_remove_edge)

    p = sub.add_parser("config"); p.add_argument("--aspect", type=float)
    p.add_argument("--story-name", default=""); p.set_defaults(f=cmd_config)

    p = sub.add_parser("add-edge"); p.add_argument("frm"); p.add_argument("to")
    p.add_argument("--style", default="solid"); p.add_argument("--label", default="")
    p.add_argument("--condition", default="")
    p.add_argument("--via", default="", help="above | below: steer one arrow's detour")
    p.set_defaults(f=cmd_add_edge)

    p = sub.add_parser("leaf"); p.add_argument("--anchor", required=True); p.add_argument("--title", required=True)
    p.add_argument("--line", required=True); p.add_argument("--label", default="")
    p.add_argument("--side", default="above"); p.add_argument("--agent", default="")
    p.set_defaults(f=cmd_leaf)

    p = sub.add_parser("open-end"); p.add_argument("--box", required=True)
    p.add_argument("--kind", choices=["in", "out"], required=True)
    p.add_argument("--note", required=True); p.add_argument("--hint", default="")
    p.set_defaults(f=cmd_open_end)

    p = sub.add_parser("claim"); p.add_argument("end"); p.add_argument("--agent", required=True)
    p.add_argument("--role", default="branch"); p.set_defaults(f=cmd_claim)

    p = sub.add_parser("close-end"); p.add_argument("end"); p.add_argument("--link")
    p.add_argument("--leaf"); p.add_argument("--reason"); p.set_defaults(f=cmd_close_end)

    p = sub.add_parser("build"); p.add_argument("--look"); p.add_argument("--tiles", action="store_true")
    p.add_argument("--scale", type=float, default=1.5); p.set_defaults(f=cmd_build)

    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
