#!/usr/bin/env python3
"""Render a .excalidraw file to PNG with Excalidraw's own exporter (headless Chromium).

Usage:
    python3 render_flow.py diagram.excalidraw [-o diagram.png] [--light] [--scale 2]
                           [--max-side 8000] [--max-pixels 50000000] [--tiles]

The viewport is sized to the diagram (no blank lower part on tall diagrams) and the output
scale is lowered automatically so neither side exceeds --max-side px and the total stays under
--max-pixels (PIL refuses images above ~89 MP, and headless
Chromium silently renders everything below ~8192 px as BLANK, so we stay under 8000). --tiles also writes <name>.tiles/NN.png,
overlapping crops of 1500x1100 diagram px at readable size: LOOK AT THESE, not only at the overview.

Default is dark mode, because that is how the diagrams are viewed. The render runs
locally in a headless browser; only the Excalidraw library itself is fetched from a CDN.
Needs: pip install playwright && playwright install chromium (already present on this Mac).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXCALIDRAW = "https://esm.sh/@excalidraw/excalidraw@0.18.0?bundle"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:%(bg)s}#root svg{display:block}</style></head>
<body><div id="root"></div>
<script type="module">
import { exportToSvg } from "%(lib)s";
window.render = async (data, dark) => {
  try {
    const svg = await exportToSvg({
      elements: data.elements,
      appState: { ...(data.appState||{}), exportBackground: true, exportWithDarkMode: dark,
                  viewBackgroundColor: "#ffffff", exportPadding: 40 },
      files: data.files || {},
    });
    // Excalidraw multiplies the svg size by devicePixelRatio; force 1 svg unit = 1 CSS px so that
    // the screenshot scale is exactly the device scale factor we ask for.
    const vb = svg.viewBox.baseVal;
    svg.setAttribute("width", vb.width);
    svg.setAttribute("height", vb.height);
    document.getElementById("root").appendChild(svg);
    return { ok: true, w: vb.width, h: vb.height };
  } catch (e) { return { ok: false, error: String(e && e.stack || e) }; }
};
window.ready = true;
</script></body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--light", action="store_true", help="render in light mode instead of dark")
    ap.add_argument("--scale", type=float, default=2)
    ap.add_argument("--max-side", type=int, default=8000, help="cap for the longer side of the PNG in px (headless Chromium renders blank past ~8192)")
    ap.add_argument("--max-pixels", type=int, default=50_000_000, help="cap for width*height of the PNG")
    ap.add_argument("--tiles", action="store_true", help="also write overlapping readable crops to <name>.tiles/")
    ap.add_argument("--tile-size", default="1500x1100", help="tile size in diagram units (px at scale 1), WxH")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    src = Path(args.file)
    data = json.loads(src.read_text())
    out = Path(args.out) if args.out else src.with_suffix(".png")
    dark = not args.light
    html = PAGE % {"lib": EXCALIDRAW, "bg": "#121212" if dark else "#ffffff"}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(device_scale_factor=1, viewport={"width": 1600, "height": 1000})
        page.set_content(html)
        page.wait_for_function("window.ready === true", timeout=60000)
        res = page.evaluate("([d, dark]) => window.render(d, dark)", [data, dark])
        if not res.get("ok"):
            print("render failed:", res.get("error"), file=sys.stderr)
            sys.exit(1)
        w, h = float(res["w"]), float(res["h"])
        # size the viewport to the diagram, and pick the largest scale that respects the caps
        scale = min(args.scale, args.max_side / max(w, h), (args.max_pixels / (w * h)) ** 0.5)
        if scale < args.scale:
            print(f"note: scale lowered {args.scale} -> {scale:.2f} to keep the PNG within limits; "
                  f"use --tiles (or crop the .excalidraw into parts) to read the details")
        page.close()
        page = browser.new_page(device_scale_factor=scale,
                                viewport={"width": int(w) + 2, "height": int(h) + 2})
        page.set_content(html)
        page.wait_for_function("window.ready === true", timeout=60000)
        res = page.evaluate("([d, dark]) => window.render(d, dark)", [data, dark])
        page.wait_for_timeout(800)  # let embedded fonts settle
        page.locator("#root svg").screenshot(path=str(out))
        browser.close()
    print(f"rendered {out}  ({res['w']}x{res['h']} svg px @ {scale:.2f}x, {'dark' if dark else 'light'})")
    if args.tiles:
        write_tiles(out, args.tile_size, scale, data)


def write_tiles(png: Path, size: str, scale: float, data: dict | None = None) -> None:
    try:
        from PIL import Image
    except ImportError:
        print("--tiles needs Pillow (pip install pillow)", file=sys.stderr)
        return
    Image.MAX_IMAGE_PIXELS = None
    tw, th = (int(v) for v in size.lower().split("x"))
    im = Image.open(png).convert("RGB")
    bg = im.getpixel((0, 0))
    W, H = im.size
    folder = png.with_suffix(".tiles")
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()
    # content boxes in image px: text and leaf rectangles. A tile that only shows frame borders or a bare
    # arrow line has nothing to review and is skipped (it would just be a blank picture).
    content: list[tuple[float, float, float, float]] = []
    if data:
        els = [e for e in data.get("elements", []) if not e.get("isDeleted")]
        xs, ys = [], []
        for e in els:
            if e["type"] == "arrow":
                xs += [e["x"] + p[0] for p in e["points"]]
                ys += [e["y"] + p[1] for p in e["points"]]
            else:
                xs += [e["x"], e["x"] + e["width"]]
                ys += [e["y"], e["y"] + e["height"]]
        ox, oy = min(xs) - 40, min(ys) - 40   # exportPadding = 40
        rects = [e for e in els if e["type"] == "rectangle"]

        def holds_rect(r):
            return any(o is not r and o["x"] >= r["x"] - 1 and o["y"] >= r["y"] - 1 and
                       o["x"] + o["width"] <= r["x"] + r["width"] + 1 and o["y"] + o["height"] <= r["y"] + r["height"] + 1
                       for o in rects)
        for e in els:
            if e["type"] == "text" or (e["type"] == "rectangle" and not holds_rect(e)):
                content.append(((e["x"] - ox) * scale, (e["y"] - oy) * scale, (e["x"] + e["width"] - ox) * scale, (e["y"] + e["height"] - oy) * scale))
    # content boxes in image px: text and leaf rectangles. A tile that only shows frame borders or a bare
    # arrow line has nothing to review and is skipped (it would just be a blank picture).
    content: list[tuple[float, float, float, float]] = []
    if data:
        els = [e for e in data.get("elements", []) if not e.get("isDeleted")]
        xs, ys = [], []
        for e in els:
            if e["type"] == "arrow":
                xs += [e["x"] + p[0] for p in e["points"]]
                ys += [e["y"] + p[1] for p in e["points"]]
            else:
                xs += [e["x"], e["x"] + e["width"]]
                ys += [e["y"], e["y"] + e["height"]]
        ox, oy = min(xs) - 40, min(ys) - 40   # exportPadding = 40
        rects = [e for e in els if e["type"] == "rectangle"]

        def holds_rect(r):
            return any(o is not r and o["x"] >= r["x"] - 1 and o["y"] >= r["y"] - 1 and
                       o["x"] + o["width"] <= r["x"] + r["width"] + 1 and o["y"] + o["height"] <= r["y"] + r["height"] + 1
                       for o in rects)
        for e in els:
            if e["type"] == "text" or (e["type"] == "rectangle" and not holds_rect(e)):
                content.append(((e["x"] - ox) * scale, (e["y"] - oy) * scale, (e["x"] + e["width"] - ox) * scale, (e["y"] + e["height"] - oy) * scale))
    sw, sh = tw * scale, th * scale
    step_x, step_y = sw * 0.9, sh * 0.9
    n, y = 0, 0.0
    while y < H - sh * 0.1:
        x = 0.0
        while x < W - sw * 0.1:
            tile = im.crop((int(x), int(y), int(min(x + sw, W)), int(min(y + sh, H))))
            small = tile.resize((40, 30))
            busy = any(small.getpixel((i, j)) != bg for i in range(40) for j in range(30))
            if busy and content:
                x1, y1 = min(x + sw, W), min(y + sh, H)
                busy = any(c[0] < x1 and c[2] > x and c[1] < y1 and c[3] > y for c in content)
            if busy:
                n += 1
                if scale > 1:  # keep tiles viewer-friendly: 1 diagram px = 1 image px
                    tile = tile.resize((max(1, int(tile.width / scale)), max(1, int(tile.height / scale))), Image.LANCZOS)
                tile.save(folder / f"{n:02d}_x{int(x / scale)}_y{int(y / scale)}.png")
            x += step_x
        y += step_y
    print(f"wrote {n} tiles to {folder}/ ({tw}x{th} diagram px each, 10% overlap; 16 px text is readable)")


if __name__ == "__main__":
    main()
