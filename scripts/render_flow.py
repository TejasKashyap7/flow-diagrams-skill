#!/usr/bin/env python3
"""Render a .excalidraw file to PNG with Excalidraw's own exporter (headless Chromium).

Usage:
    python3 render_flow.py diagram.excalidraw [-o diagram.png] [--light] [--scale 2]
    python3 render_flow.py diagram.excalidraw --tiles   # 1500x1100 crops + an overview

Default is dark mode, because that is how the diagrams are viewed. The render runs
locally in a headless browser; only the Excalidraw library itself is fetched from a CDN.
Needs: pip install playwright && playwright install chromium

Chromium's screenshot path has a texture-size ceiling around 16,384px: past it, a
single screenshot either errors out or — worse — silently renders blank beyond that
point with no warning. This script checks the diagram's real size against that ceiling
before capturing, and switches to --tiles (small crops, each well under the ceiling,
captured by moving the SVG's own viewBox rather than photographing a giant canvas)
instead of ever risking a silent truncation.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print(
        "render_flow.py needs Playwright, which isn't installed.\n"
        "Install it once with:\n"
        "    pip install playwright && playwright install chromium\n"
        "(on a system that blocks plain pip, add --break-system-packages to the pip install)",
        file=sys.stderr,
    )
    sys.exit(1)

EXCALIDRAW = "https://esm.sh/@excalidraw/excalidraw@0.18.0?bundle"
SCREENSHOT_CEILING = 15_500  # px; Chromium's own ceiling is ~16,384px — stay well clear of it
TILE_W, TILE_H = 1500, 1100
TILE_OVERLAP = 0.10
OVERVIEW_MAX = 2000  # longest side of the overview thumbnail, px
EXPORT_PADDING = 40  # must match exportPadding in PAGE below — --crop maps canvas coordinates
                     # onto the exported SVG with it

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
    document.getElementById("root").appendChild(svg);
    return { ok: true, w: svg.getAttribute("width"), h: svg.getAttribute("height") };
  } catch (e) { return { ok: false, error: String(e && e.stack || e) }; }
};
// Re-windows the already-exported SVG instead of re-exporting: viewBox picks the
// region, width/height picks the output pixel size (smaller than the region = a
// scaled-down overview; equal to the region = a 1:1 tile). Either way the captured
// texture stays small, so this is what keeps huge diagrams off Chromium's ceiling.
window.setWindow = (x, y, w, h, outW, outH) => {
  const svg = document.querySelector("#root svg");
  svg.setAttribute("viewBox", `${x} ${y} ${w} ${h}`);
  svg.setAttribute("width", outW ?? w);
  svg.setAttribute("height", outH ?? h);
};
window.ready = true;
</script></body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--light", action="store_true", help="render in light mode instead of dark")
    ap.add_argument("--scale", type=float, default=2)
    ap.add_argument("--crop", nargs=4, type=float, metavar=("X", "Y", "W", "H"),
                     help="render only this rectangle of the diagram, in the same canvas "
                          "coordinates build_flow.py's own layout warnings print (~(x,y)px). "
                          "This is what `tree.py build --look BOX` uses to show one new block "
                          "and its neighbours close up, instead of a whole-diagram PNG.")
    ap.add_argument("--tiles", action="store_true",
                     help=f"export {TILE_W}x{TILE_H} crops (10%% overlap) plus an overview, "
                          "instead of one PNG. Also kicks in automatically if the diagram "
                          "is too wide/tall to screenshot safely in one piece.")
    args = ap.parse_args()

    src = Path(args.file)
    data = json.loads(src.read_text())
    out = Path(args.out) if args.out else src.with_suffix(".png")
    dark = not args.light
    html = PAGE % {"lib": EXCALIDRAW, "bg": "#121212" if dark else "#ffffff"}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # device_scale_factor is deliberately always 1: exportToSvg bakes window.devicePixelRatio
        # into the SVG's own width/height/viewBox, so a non-1 device_scale_factor here would get
        # applied twice (once by Excalidraw, again when Playwright rasterises the screenshot),
        # silently squaring the output size. --scale is instead applied below with setWindow,
        # which resizes the already-exported SVG by exactly one factor.
        page = browser.new_page(device_scale_factor=1, viewport={"width": 1600, "height": 1000})
        page.set_content(html)
        page.wait_for_function("window.ready === true", timeout=60000)
        res = page.evaluate("([d, dark]) => window.render(d, dark)", [data, dark])
        if not res.get("ok"):
            print("render failed:", res.get("error"), file=sys.stderr)
            sys.exit(1)
        page.wait_for_timeout(800)  # let embedded fonts settle
        full_w, full_h = float(res["w"]), float(res["h"])
        final_w, final_h = full_w * args.scale, full_h * args.scale

        if args.crop:
            # Excalidraw's exported SVG starts at (0, 0) with the content shifted by its own
            # bounding box and exportPadding, so a canvas coordinate from build_flow.py's
            # report maps onto the SVG by the same shift. Everything after that is one
            # setWindow call — the same mechanism --tiles uses, just with a chosen rectangle.
            els = [e for e in data.get("elements", []) if not e.get("isDeleted")]
            min_x = min((e["x"] for e in els), default=0.0)
            min_y = min((e["y"] for e in els), default=0.0)
            cx, cy, cw, ch = args.crop
            vx = max(0.0, cx - min_x + EXPORT_PADDING)
            vy = max(0.0, cy - min_y + EXPORT_PADDING)
            vw = max(1.0, min(cw, full_w - vx))
            vh = max(1.0, min(ch, full_h - vy))
            out_w, out_h = vw * args.scale, vh * args.scale
            page.evaluate("(a) => window.setWindow(...a)", [vx, vy, vw, vh, out_w, out_h])
            page.locator("#root svg").screenshot(path=str(out))
            browser.close()
            print(f"rendered {out}  (crop {vw:.0f}x{vh:.0f} at ({cx:.0f},{cy:.0f}) "
                  f"@ {args.scale}x, {'dark' if dark else 'light'})")
            return

        auto_tiled = False
        if not args.tiles and max(final_w, final_h) > SCREENSHOT_CEILING:
            print(f"WARNING: this diagram would screenshot at {final_w:.0f}x{final_h:.0f}px, past "
                  f"Chromium's ~16,384px screenshot ceiling — a single capture would silently come out "
                  f"blank past that point, not error. Switching to --tiles automatically; pass --tiles "
                  f"yourself to skip this check, or shrink the diagram (see build_flow.py's layout "
                  f"warnings) to get one PNG.", file=sys.stderr)
            args.tiles = True
            auto_tiled = True

        if not args.tiles:
            if args.scale != 1:
                page.evaluate("(a) => window.setWindow(...a)", [0, 0, full_w, full_h, final_w, final_h])
            page.locator("#root svg").screenshot(path=str(out))
            browser.close()
            print(f"rendered {out}  ({final_w:.0f}x{final_h:.0f} @ {args.scale}x, {'dark' if dark else 'light'})")
            return

        tile_w, tile_h = TILE_W, TILE_H  # fixed output size regardless of --scale
        step_w, step_h = tile_w * (1 - TILE_OVERLAP), tile_h * (1 - TILE_OVERLAP)
        cols = max(1, math.ceil(max(full_w - tile_w, 0) / step_w) + 1)
        rows = max(1, math.ceil(max(full_h - tile_h, 0) / step_h) + 1)

        tiles_dir = out.parent / (out.stem + "_tiles")
        tiles_dir.mkdir(exist_ok=True)
        tile_paths = []
        for r in range(rows):
            for c in range(cols):
                x = min(c * step_w, max(full_w - tile_w, 0))
                y = min(r * step_h, max(full_h - tile_h, 0))
                w, h = min(tile_w, full_w), min(tile_h, full_h)
                page.evaluate("(a) => window.setWindow(...a)", [x, y, w, h, None, None])
                tp = tiles_dir / f"tile_r{r}_c{c}.png"
                page.locator("#root svg").screenshot(path=str(tp))
                tile_paths.append(tp)

        overview_scale = min(1.0, OVERVIEW_MAX / max(full_w, full_h))
        ov_w, ov_h = full_w * overview_scale, full_h * overview_scale
        page.evaluate("(a) => window.setWindow(...a)", [0, 0, full_w, full_h, ov_w, ov_h])
        overview_path = out.parent / (out.stem + "_overview.png")
        page.locator("#root svg").screenshot(path=str(overview_path))
        browser.close()

    note = " (auto-switched: the diagram was too big for one screenshot)" if auto_tiled else ""
    print(f"wrote {len(tile_paths)} tiles to {tiles_dir}/ ({cols}x{rows} grid, {TILE_W}x{TILE_H} each, "
          f"{int(TILE_OVERLAP * 100)}% overlap) and {overview_path} ({ov_w:.0f}x{ov_h:.0f}){note}")
    print("Read the overview first for layout/crossings, then open tiles for label/wording detail.")


if __name__ == "__main__":
    main()
