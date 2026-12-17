"""The viewer: a static site (works from disk and on GitHub Pages / any web host).

Layout written by :func:`write_site`::

    index.html              the viewer
    data/base.js            projection frame + original outlines (shared)
    data/cutter-<d>.js      cut outlines, colours and stats for cutter <d> mm
    cutter-<d>mm/...        downloads for that cutter (SVG, DXF, CSV, zip)

Data files are plain scripts (``window.WM_... = {...}``) rather than JSON so
the viewer also works when opened straight from disk (``file://``), where
browsers block ``fetch``. Cutter files are loaded on demand.
"""

from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import box

from .export import sheet_size, svg_path_data, to_sheet
from .pipeline import WorldMap

# Display precision: 0.1 mm is far finer than anyone will see on screen, and the
# downloads (SVG/DXF) keep full precision.
DISPLAY_TOLERANCE = 0.05


def _path(geom, height: float) -> str:
    if geom.is_empty:
        return ""
    return svg_path_data(geom.simplify(DISPLAY_TOLERANCE, preserve_topology=True), height, precision=1)


def cutter_id(wm: WorldMap) -> str:
    return f"{wm.config.tool_diameter:g}"


def cutter_dir(wm: WorldMap) -> str:
    return f"cutter-{cutter_id(wm)}mm"


def _box(minx: float, miny: float, maxx: float, maxy: float, height: float) -> list[float]:
    """[x, y, w, h] in SVG coordinates (y down), rounded."""
    return [round(v, 2) for v in (minx, height - maxy, maxx - minx, maxy - miny)]


def base_data(wm: WorldMap, variants: list[WorldMap]) -> dict:
    """Everything that does not depend on the cutter."""
    width, height = sheet_size(wm)
    countries = []
    for code, res in sorted(wm.results.items()):
        orig = to_sheet(wm, res.original)
        focus = to_sheet(wm, box(*res.focus_bounds()))
        # Extent covers the original and the cut outline of every variant.
        extent = orig
        for v in variants:
            extent = extent.union(to_sheet(v, v.results[code].cut).envelope)
        countries.append(
            {
                "code": code,
                "name": wm.countries[code].name,
                "orig": _path(orig, height),
                "origArea": round(res.original.area, 2),
                "bbox": _box(*focus.bounds, height),
                "extent": _box(*extent.bounds, height),
            }
        )
    cfg = wm.config
    return {
        "width": width,
        "height": height,
        "frame": _path(to_sheet(wm, wm.frame), height),
        "palette": cfg.palette,
        "settings": {
            "projection": cfg.projection,
            "resolution": cfg.resolution,
            "widthMm": cfg.width_mm,
            "minArea": cfg.min_area_mm2,
            "nearMm": cfg.near_mm,
            "scale": round(wm.projection.scale_denominator),
        },
        "cutters": [
            {
                "id": cutter_id(v),
                "diameter": v.config.tool_diameter,
                "dir": cutter_dir(v),
            }
            for v in variants
        ],
        "countries": countries,
    }


def cutter_data(wm: WorldMap) -> dict:
    """Cut outlines, colours and stats for one cutter."""
    _, height = sheet_size(wm)
    neighbours: dict[str, set[str]] = {}
    if wm.colouring:
        for a, b in wm.colouring.borders | wm.colouring.near:
            neighbours.setdefault(a, set()).add(b)
            neighbours.setdefault(b, set()).add(a)
    countries = {}
    for code, res in sorted(wm.results.items()):
        gap = wm.gap(code)
        cut = to_sheet(wm, res.cut)
        ref = cut if not cut.is_empty else to_sheet(wm, res.original)
        pt = ref.representative_point()
        countries[code] = {
            "status": res.status,
            "colourIndex": wm.colour_index(code),
            "cut": _path(cut, height),
            "added": _path(to_sheet(wm, res.added), height),
            "gap": _path(to_sheet(wm, gap), height),
            "label": [round(pt.x, 2), round(height - pt.y, 2)],
            "pieces": len(res.parts),
            "area": round(res.cut.area, 2),
            "addedArea": round(res.added.area, 3),
            "removedArea": round(res.removed.area, 3),
            "gapArea": round(gap.area, 3),
            "dropped": res.dropped_parts,
            "droppedArea": round(res.dropped_area, 2),
            "defect": round(res.defect_area, 3),
            "notes": res.notes,
            "neighbours": sorted(neighbours.get(code, ())),
            "size": [round(cut.bounds[2] - cut.bounds[0], 1), round(cut.bounds[3] - cut.bounds[1], 1)]
            if not cut.is_empty
            else None,
        }
    return {
        "id": cutter_id(wm),
        "diameter": wm.config.tool_diameter,
        "conflicts": {
            "border": wm.colouring.conflicts("border") if wm.colouring else [],
            "near": wm.colouring.conflicts("near") if wm.colouring else [],
        },
        "countries": countries,
    }


def _js(var: str, key: str | None, data: dict) -> str:
    payload = json.dumps(data, separators=(",", ":"))
    if key is None:
        return f"window.{var}={payload};\n"
    return f"(window.{var}=window.{var}||{{}})[{json.dumps(key)}]={payload};\n"


def write_site(variants: list[WorldMap], out: Path) -> Path:
    """Write index.html and the data files for one or more cutter variants
    (the first is shown by default). Downloads are written separately."""
    if not variants:
        raise ValueError("need at least one variant")
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "base.js").write_text(_js("WM_BASE", None, base_data(variants[0], variants)), encoding="utf-8")
    for wm in variants:
        path = data_dir / f"cutter-{cutter_id(wm)}.js"
        path.write_text(_js("WM_CUTTERS", cutter_id(wm), cutter_data(wm)), encoding="utf-8")
    index = out / "index.html"
    index.write_text(TEMPLATE, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")  # serve as-is on GitHub Pages
    return index


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>World map – cut outline viewer</title>
<style>
  :root {
    --bg: #f6f7f9; --panel: #fff; --ink: #1d2430; --muted: #667085; --line: #d9dee5;
    --sea: #eaf2f8; --added: #d92d20; --gap: #1570ef; --accent: #344054; --side: 380px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
    color: var(--ink); background: var(--bg); }
  body { display: grid; grid-template-columns: minmax(0, 1fr) 6px var(--side); grid-template-rows: auto minmax(0, 1fr);
    height: 100vh; }
  header { grid-column: 1 / -1; display: flex; gap: 10px 22px; align-items: center; padding: 8px 16px;
    border-bottom: 1px solid var(--line); background: var(--panel); flex-wrap: wrap; }
  header h1 { font-size: 16px; margin: 0; font-weight: 600; }
  .stat { color: var(--muted); font-size: 13px; }
  .stat b { color: var(--ink); font-weight: 600; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; }
  .seg button { font: inherit; font-size: 13px; padding: 4px 10px; border: 0; background: #fff; cursor: pointer; color: var(--ink); }
  .seg button + button { border-left: 1px solid var(--line); }
  .seg button[aria-pressed="true"] { background: var(--accent); color: #fff; }
  .seg button:disabled { cursor: progress; }
  .swatches { display: flex; gap: 10px; }
  .sw { display: flex; align-items: center; gap: 4px; font-size: 13px; color: var(--muted); }
  .sw i { width: 14px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid #0002; }
  .downloads a { color: var(--accent); margin-right: 8px; }
  #mapwrap { position: relative; overflow: hidden; min-width: 0; }
  #map { width: 100%; height: 100%; display: block; cursor: grab; background: #fff; touch-action: none; }
  #map.drag { cursor: grabbing; }
  .toolbar { position: absolute; left: 12px; top: 12px; display: flex; gap: 6px; flex-wrap: wrap;
    background: #fffe; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; }
  .toolbar label { font-size: 13px; display: flex; gap: 4px; align-items: center; cursor: pointer; }
  .toolbar button { font: inherit; font-size: 13px; padding: 2px 8px; border: 1px solid var(--line);
    background: #fff; border-radius: 6px; cursor: pointer; }
  .hint { position: absolute; left: 12px; bottom: 10px; font-size: 12px; color: var(--muted); }
  #loading { position: absolute; right: 12px; top: 12px; font-size: 13px; color: var(--muted); display: none;
    background: #fffe; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--line); }
  #resizer { background: var(--line); cursor: col-resize; position: relative; touch-action: none; }
  #resizer::after { content: ""; position: absolute; left: 1px; right: 1px; top: 50%; height: 36px; margin-top: -18px;
    border-left: 1px dotted #8a94a6; border-right: 1px dotted #8a94a6; }
  #resizer:hover, #resizer.active, #resizer:focus-visible { background: #b9c2cf; outline: none; }
  aside { background: var(--panel); display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .search { padding: 10px 12px; border-bottom: 1px solid var(--line); display: flex; gap: 6px; }
  .search input, .search select { font: inherit; padding: 5px 8px; border: 1px solid var(--line); border-radius: 6px; }
  .search input { flex: 1; min-width: 0; }
  #detail { padding: 12px; border-bottom: 1px solid var(--line); overflow: auto; max-height: 75%; flex: none; }
  #detail h2 { margin: 0 0 4px; font-size: 16px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  #detail h2 i { width: 14px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid #0002; }
  #zoom { width: 100%; aspect-ratio: 4 / 3; border: 1px solid var(--line); border-radius: 6px; background: var(--sea); display: block; }
  .legend { display: flex; gap: 4px 12px; flex-wrap: wrap; font-size: 12px; color: var(--muted); margin: 6px 0; }
  .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; margin-right: 4px;
    vertical-align: -1px; border-radius: 2px; background: var(--c); border: 1px solid #0003; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 6px; }
  td { padding: 2px 0; } td:last-child { text-align: right; font-variant-numeric: tabular-nums; }
  td:first-child { color: var(--muted); }
  .notes { font-size: 12px; color: var(--added); margin-top: 6px; }
  .badge { font-size: 11px; padding: 1px 6px; border-radius: 9px; background: #eef1f5; color: var(--muted); font-weight: 500; }
  .badge.omitted { background: #fee4e2; color: #b42318; } .badge.reduced { background: #fef0c7; color: #b54708; }
  #list { overflow: auto; flex: 1; min-height: 80px; }
  #list div { padding: 4px 12px; cursor: pointer; display: flex; gap: 8px; align-items: center; font-size: 13px; }
  #list div:hover { background: #f2f4f7; } #list div.sel { background: #e8eefc; }
  #list i { width: 10px; height: 10px; border-radius: 2px; flex: none; border: 1px solid #0002; }
  #list .code { color: var(--muted); font-size: 12px; margin-left: auto; }
  .neigh a { color: var(--accent); cursor: pointer; text-decoration: underline dotted; margin-right: 6px; }
  path.piece { stroke: #333; stroke-width: 0.25; vector-effect: non-scaling-stroke; }
  path.piece:hover { filter: brightness(0.85); }
  path.piece.sel { stroke: #000; stroke-width: 2; }
  @media (max-width: 800px) {
    body { grid-template-columns: 1fr; grid-template-rows: auto 55vh auto; height: auto; }
    #resizer { display: none; }
    #detail { max-height: none; }
    #list { max-height: 40vh; }
  }
</style>
<script src="data/base.js"></script>
</head>
<body>
<header>
  <h1>World map – cut outlines</h1>
  <span class="stat">Cutter</span><span class="seg" id="cutters" role="group" aria-label="Cutter diameter"></span>
  <div class="stat" id="stats"></div>
  <div class="swatches" id="swatches"></div>
  <div class="stat downloads" id="downloads"></div>
</header>
<div id="mapwrap">
  <svg id="map" xmlns="http://www.w3.org/2000/svg"></svg>
  <div class="toolbar">
    <label><input type="checkbox" id="tCut" checked> cut outlines</label>
    <label><input type="checkbox" id="tOrig"> original outlines</label>
    <label><input type="checkbox" id="tChanges"> changes</label>
    <label><input type="checkbox" id="tOmitted" checked> omitted</label>
    <label><input type="checkbox" id="tLabels"> labels</label>
    <button id="reset">reset view</button>
  </div>
  <div id="loading">Loading…</div>
  <div class="hint">Scroll to zoom · drag to pan · click a country to inspect · map units are mm</div>
</div>
<div id="resizer" role="separator" aria-orientation="vertical" aria-label="Resize side panel" tabindex="0"
     title="Drag to resize · double-click to reset"></div>
<aside>
  <div class="search">
    <input id="q" placeholder="Search country or code…">
    <select id="filter"><option value="">all</option><option value="ok">ok</option>
      <option value="reduced">reduced</option><option value="omitted">omitted</option></select>
  </div>
  <div id="detail"><p class="stat">Select a country to compare its original outline with the cut outline.</p></div>
  <div id="list"></div>
</aside>
<script>
"use strict";
const B = window.WM_BASE;
const NS = "http://www.w3.org/2000/svg";
const S = B.settings;
const $ = id => document.getElementById(id);
const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (n, d = 1) => n.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
const base = Object.fromEntries(B.countries.map(c => [c.code, c]));
const sortedBase = [...B.countries].sort((a, b) => a.name.localeCompare(b.name));

let C = null;            // current cutter data
let current = null;      // selected country code
const colourOf = x => (x && x.colourIndex != null ? B.palette[x.colourIndex] : null);

// ---------------------------------------------------------------- data loading
function loadCutter(id) {
  window.WM_CUTTERS = window.WM_CUTTERS || {};
  if (window.WM_CUTTERS[id]) return Promise.resolve(window.WM_CUTTERS[id]);
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = `data/cutter-${id}.js`;
    s.onload = () => window.WM_CUTTERS[id] ? resolve(window.WM_CUTTERS[id]) : reject(new Error("no data"));
    s.onerror = () => reject(new Error(`could not load ${s.src}`));
    document.head.appendChild(s);
  });
}

// ---------------------------------------------------------------- resizable side panel
(function setupResizer() {
  const r = $("resizer"), min = 260;
  const max = () => Math.max(min, window.innerWidth * 0.75);
  const set = w => {
    w = Math.round(Math.min(max(), Math.max(min, w)));
    document.body.style.setProperty("--side", w + "px");
    try { localStorage.setItem("wm-side", w); } catch (e) {}
  };
  const saved = parseFloat((() => { try { return localStorage.getItem("wm-side"); } catch (e) { return null; } })());
  if (saved) set(saved);
  r.addEventListener("pointerdown", e => {
    r.setPointerCapture(e.pointerId); r.classList.add("active"); e.preventDefault();
  });
  r.addEventListener("pointermove", e => {
    if (r.hasPointerCapture(e.pointerId)) set(window.innerWidth - e.clientX - r.offsetWidth / 2);
  });
  r.addEventListener("pointerup", e => { r.releasePointerCapture(e.pointerId); r.classList.remove("active"); });
  r.addEventListener("dblclick", () => set(380));
  r.addEventListener("keydown", e => {
    const w = $("resizer").nextElementSibling.getBoundingClientRect().width;
    if (e.key === "ArrowLeft") { set(w + 20); e.preventDefault(); }
    if (e.key === "ArrowRight") { set(w - 20); e.preventDefault(); }
  });
})();

// ---------------------------------------------------------------- main map
const map = $("map");
const full = [0, 0, B.width, B.height];
let vb = [...full];
const setVB = () => map.setAttribute("viewBox", vb.join(" "));
setVB();
el("path", { d: B.frame, fill: "#eaf2f8", stroke: "#9ab", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, map);
const gCut = el("g", {}, map),
      gChanges = el("g", { display: "none" }, map),
      gOrig = el("g", { display: "none", fill: "none", stroke: "#000", "stroke-width": 0.6,
                        "stroke-dasharray": "3 2", "vector-effect": "non-scaling-stroke", "pointer-events": "none" }, map),
      gOmit = el("g", {}, map),
      gLab = el("g", { display: "none", "font-size": 3, "text-anchor": "middle",
                       "dominant-baseline": "middle", fill: "#222", "pointer-events": "none" }, map);
for (const b of B.countries) if (b.orig) el("path", { d: b.orig }, gOrig);
const toggle = (id, g) => $(id).addEventListener("change", e => g.setAttribute("display", e.target.checked ? "inline" : "none"));
toggle("tCut", gCut); toggle("tOrig", gOrig); toggle("tChanges", gChanges); toggle("tOmitted", gOmit); toggle("tLabels", gLab);

let pieceEls = {};
function drawCutter() {
  for (const g of [gCut, gChanges, gOmit, gLab]) g.replaceChildren();
  pieceEls = {};
  for (const b of B.countries) {
    const c = C.countries[b.code];
    if (c.cut) {
      const p = el("path", { d: c.cut, fill: colourOf(c) || "#ccc", "fill-rule": "evenodd", class: "piece" }, gCut);
      el("title", {}, p).textContent = `${b.name} (${b.code})`;
      p.addEventListener("click", () => select(b.code));
      pieceEls[b.code] = p;
      el("text", { x: c.label[0], y: c.label[1] }, gLab).textContent = b.code;
    } else {
      const m = el("circle", { cx: c.label[0], cy: c.label[1], r: 4, fill: "none", stroke: "#d92d20",
                               "stroke-width": 1.5, "vector-effect": "non-scaling-stroke", style: "cursor:pointer" }, gOmit);
      el("title", {}, m).textContent = `${b.name} (${b.code}) – omitted`;
      m.addEventListener("click", () => select(b.code));
    }
    if (c.added) el("path", { d: c.added, fill: "#d92d20" }, gChanges);
    if (c.gap) el("path", { d: c.gap, fill: "#1570ef" }, gChanges);
  }
}

// pan / zoom (mouse wheel, drag, and two-finger pinch)
const toMap = (x, y) => {
  const r = map.getBoundingClientRect();
  const s = Math.max(vb[2] / r.width, vb[3] / r.height);
  const ox = vb[0] + (vb[2] - r.width * s) / 2, oy = vb[1] + (vb[3] - r.height * s) / 2;
  return [ox + (x - r.left) * s, oy + (y - r.top) * s, s];
};
function zoomAt(mx, my, k) {
  const w = Math.min(full[2] * 1.5, Math.max(5, vb[2] * k));
  const f = w / vb[2];
  vb = [mx - (mx - vb[0]) * f, my - (my - vb[1]) * f, vb[2] * f, vb[3] * f];
  setVB();
}
map.addEventListener("wheel", e => {
  e.preventDefault();
  const [mx, my] = toMap(e.clientX, e.clientY);
  zoomAt(mx, my, Math.exp(e.deltaY * 0.0015));
}, { passive: false });
const pointers = new Map();
let drag = null, pinch = null;
map.addEventListener("pointerdown", e => {
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pointers.size === 1) drag = { x: e.clientX, y: e.clientY, vb: [...vb], moved: false };
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]) };
    drag = null;
  }
});
window.addEventListener("pointermove", e => {
  if (!pointers.has(e.pointerId)) return;
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pinch && pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    const [mx, my] = toMap((a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
    zoomAt(mx, my, pinch.d / d);
    pinch.d = d;
    return;
  }
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 4) return;
  drag.moved = true; map.classList.add("drag");
  const [, , s] = toMap(e.clientX, e.clientY);
  vb = [drag.vb[0] - dx * s, drag.vb[1] - dy * s, vb[2], vb[3]];
  setVB();
});
const endPointer = e => {
  pointers.delete(e.pointerId);
  if (pointers.size < 2) pinch = null;
  if (pointers.size === 0) { map.classList.remove("drag"); setTimeout(() => drag = null, 0); }
};
window.addEventListener("pointerup", endPointer);
window.addEventListener("pointercancel", endPointer);
map.addEventListener("click", e => { if (drag && drag.moved) e.stopPropagation(); }, true);
$("reset").onclick = () => { vb = [...full]; setVB(); };

// ---------------------------------------------------------------- header
function drawHeader() {
  const counts = { ok: 0, reduced: 0, omitted: 0 };
  Object.values(C.countries).forEach(c => counts[c.status]++);
  $("stats").innerHTML =
    `<b>${esc(S.projection)}</b> · ${fmt(B.width, 0)} × ${fmt(B.height, 0)} mm · 1:${S.scale.toLocaleString()} · ` +
    `${esc(S.resolution)} data · ${counts.ok} ok, ${counts.reduced} reduced, <b>${counts.omitted} omitted</b>` +
    (C.conflicts.border.length ? ` · <b style="color:var(--added)">${C.conflicts.border.length} colour clashes</b>` : "");
  $("swatches").innerHTML = B.palette.map((col, i) => {
    const n = Object.values(C.countries).filter(c => c.colourIndex === i).length;
    return `<span class="sw"><i style="background:${esc(col)}"></i>${i + 1}: ${n}</span>`;
  }).join("");
  const dir = B.cutters.find(x => x.id === C.id).dir;
  $("downloads").innerHTML = `Download Ø${C.diameter} mm: ` +
    `<a href="${dir}/world_map.svg" download>SVG</a><a href="${dir}/world_map.dxf" download>DXF</a>` +
    `<a href="${dir}/countries.zip" download>country DXFs (zip)</a><a href="${dir}/countries.csv" download>CSV</a>`;
  for (const btn of $("cutters").children) btn.setAttribute("aria-pressed", btn.dataset.id === C.id);
}

// ---------------------------------------------------------------- list
const list = $("list");
function renderList() {
  const q = $("q").value.trim().toLowerCase(), f = $("filter").value;
  const rows = [];
  for (const b of sortedBase) {
    const c = C.countries[b.code];
    if (f && c.status !== f) continue;
    if (q && !b.name.toLowerCase().includes(q) && !b.code.toLowerCase().includes(q)) continue;
    rows.push(`<div data-code="${b.code}"${b.code === current ? ' class="sel"' : ""}>` +
      `<i style="background:${colourOf(c) || "transparent"}"></i>${esc(b.name)}` +
      (c.status !== "ok" ? ` <span class="badge ${c.status}">${c.status}</span>` : "") +
      `<span class="code">${b.code}</span></div>`);
  }
  list.innerHTML = rows.join("");
}
list.addEventListener("click", e => { const row = e.target.closest("[data-code]"); if (row) select(row.dataset.code); });
$("q").addEventListener("input", renderList);
$("filter").addEventListener("change", renderList);

// ---------------------------------------------------------------- detail
const zoomLayers = { zCut: true, zOrig: true, zChg: true, zNb: true };
function select(code) {
  const b = base[code], c = C.countries[code];
  if (current && pieceEls[current]) pieceEls[current].classList.remove("sel");
  current = code;
  updateHash();
  if (pieceEls[code]) { pieceEls[code].classList.add("sel"); gCut.appendChild(pieceEls[code]); }
  renderList();
  const sel = list.querySelector(".sel"); if (sel) sel.scrollIntoView({ block: "nearest" });

  const [x, y, w, h] = b.bbox;
  const pad = Math.max(w, h) * 0.08 + C.diameter * 2;
  let vw = w + 2 * pad, vh = h + 2 * pad;
  if (vw / vh > 4 / 3) vh = vw * 3 / 4; else vw = vh * 4 / 3;
  const cx = x + w / 2, cy = y + h / 2;
  const zb = [cx - vw / 2, cy - vh / 2, vw, vh];
  const colour = colourOf(c);
  const sizeTxt = c.size ? `${fmt(c.size[0])} × ${fmt(c.size[1])} mm` : "–";
  const chk = id => zoomLayers[id] ? "checked" : "";
  $("detail").innerHTML = `
    <h2><i style="background:${colour || "transparent"}"></i>${esc(b.name)} <span class="badge ${c.status}">${c.status}</span></h2>
    <div class="stat">${b.code}${c.colourIndex != null ? ` · colour ${c.colourIndex + 1}` : ""} · ${sizeTxt} · cutter Ø${C.diameter} mm</div>
    <svg id="zoom" viewBox="${zb.join(" ")}" xmlns="${NS}"></svg>
    <div class="legend">
      <span style="--c:${colour || "#ccc"}">cut outline</span>
      <span style="--c:#fff">original (dashed)</span>
      <span style="--c:var(--added)">added</span>
      <span style="--c:var(--gap)">gap (no piece covers it)</span>
      <span style="--c:transparent">○ cutter Ø${C.diameter}</span>
    </div>
    <div class="legend">
      <label><input type="checkbox" id="zCut" ${chk("zCut")}> cut</label>
      <label><input type="checkbox" id="zOrig" ${chk("zOrig")}> original</label>
      <label><input type="checkbox" id="zChg" ${chk("zChg")}> changes</label>
      <label><input type="checkbox" id="zNb" ${chk("zNb")}> neighbours</label>
    </div>
    <table>
      <tr><td>Pieces</td><td>${c.pieces}</td></tr>
      <tr><td>Area original → cut</td><td>${fmt(b.origArea)} → ${fmt(c.area)} mm²</td></tr>
      <tr><td>Added / removed</td><td>${fmt(c.addedArea, 2)} / ${fmt(c.removedArea, 2)} mm²</td></tr>
      <tr><td>Removed land left as gap</td><td>${fmt(c.gapArea, 2)} mm²</td></tr>
      <tr><td>Small pieces dropped</td><td>${c.dropped} (${fmt(c.droppedArea)} mm²)</td></tr>
      <tr><td>Uncuttable remainder</td><td>${fmt(c.defect, 3)} mm²</td></tr>
    </table>
    ${c.notes.length ? `<div class="notes">${c.notes.map(esc).join("<br>")}</div>` : ""}
    ${c.neighbours.length ? `<div class="stat neigh" style="margin-top:6px">Neighbours: ${c.neighbours.map(n =>
      `<a data-code="${n}" title="${esc(base[n].name)}">${n}</a>`).join("")}</div>` : ""}`;
  $("detail").querySelectorAll(".neigh a").forEach(a => a.onclick = () => select(a.dataset.code));

  const z = $("zoom");
  const nb = el("g", { opacity: 0.35 }, z);
  for (const o of B.countries) {
    const oc = C.countries[o.code];
    if (o.code === code || !oc.cut) continue;
    const [ox, oy, ow, oh] = o.extent;
    if (ox > zb[0] + zb[2] || oy > zb[1] + zb[3] || ox + ow < zb[0] || oy + oh < zb[1]) continue;
    el("path", { d: oc.cut, fill: colourOf(oc) || "#ccc", "fill-rule": "evenodd", stroke: "#333",
                 "stroke-width": 0.5, "vector-effect": "non-scaling-stroke" }, nb);
  }
  const gc = el("g", {}, z);
  if (c.cut) el("path", { d: c.cut, fill: colour || "#ccc", "fill-rule": "evenodd", stroke: "#111",
                          "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, gc);
  const gch = el("g", {}, z);
  if (c.added) el("path", { d: c.added, fill: "#d92d20", opacity: 0.85 }, gch);
  if (c.gap) el("path", { d: c.gap, fill: "#1570ef", opacity: 0.85 }, gch);
  const go = el("g", {}, z);
  if (b.orig) el("path", { d: b.orig, fill: "none", stroke: "#000", "stroke-width": 1.2,
                           "stroke-dasharray": "4 3", "vector-effect": "non-scaling-stroke" }, go);
  const r = C.diameter / 2;
  el("circle", { cx: zb[0] + r + vw * 0.03, cy: zb[1] + vh - r - vh * 0.03, r, fill: "#fff8", stroke: "#000",
                 "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, z);
  const layers = { zCut: gc, zOrig: go, zChg: gch, zNb: nb };
  for (const [id, g] of Object.entries(layers)) {
    g.setAttribute("display", zoomLayers[id] ? "inline" : "none");
    $(id).addEventListener("change", e => {
      zoomLayers[id] = e.target.checked;
      g.setAttribute("display", e.target.checked ? "inline" : "none");
    });
  }
}

// ---------------------------------------------------------------- cutter switching + URL state
function updateHash() {
  const p = new URLSearchParams();
  if (C) p.set("cutter", C.id);
  if (current) p.set("c", current);
  history.replaceState(null, "", "#" + p.toString());
}
async function useCutter(id) {
  const buttons = [...$("cutters").children];
  buttons.forEach(b => b.disabled = true);
  $("loading").style.display = "block";
  try {
    C = await loadCutter(id);
  } catch (err) {
    $("loading").textContent = String(err.message || err);
    buttons.forEach(b => b.disabled = false);
    return;
  }
  $("loading").style.display = "none";
  buttons.forEach(b => b.disabled = false);
  drawCutter();
  drawHeader();
  renderList();
  if (current) select(current); else updateHash();
}
for (const cut of B.cutters) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.dataset.id = cut.id;
  btn.textContent = `Ø${cut.diameter} mm`;
  btn.onclick = () => { if (!C || C.id !== cut.id) useCutter(cut.id); };
  $("cutters").appendChild(btn);
}
const params = new URLSearchParams(location.hash.slice(1));
const startCutter = B.cutters.some(x => x.id === params.get("cutter")) ? params.get("cutter") : B.cutters[0].id;
if (base[params.get("c")]) current = params.get("c");
useCutter(startCutter);
</script>
</body>
</html>
"""
