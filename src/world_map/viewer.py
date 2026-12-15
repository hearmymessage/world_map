"""A self-contained HTML viewer: whole map + per-country before/after inspector."""

from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import box

from .export import sheet_size, svg_path_data, to_sheet
from .pipeline import WorldMap


def _extent(geom, height: float) -> list[float]:
    minx, miny, maxx, maxy = geom.bounds
    return [minx, height - maxy, maxx - minx, maxy - miny]


def viewer_data(wm: WorldMap) -> dict:
    _, height = sheet_size(wm)
    countries = []
    neighbours = {}
    if wm.colouring:
        for a, b in wm.colouring.borders | wm.colouring.near:
            neighbours.setdefault(a, set()).add(b)
            neighbours.setdefault(b, set()).add(a)
    for code, res in sorted(wm.results.items()):
        gap = wm.gap(code)
        orig = to_sheet(wm, res.original)
        cut = to_sheet(wm, res.cut)
        ref = cut if not cut.is_empty else orig
        fminx, fminy, fmaxx, fmaxy = res.focus_bounds()
        minx, miny, maxx, maxy = to_sheet(wm, box(fminx, fminy, fmaxx, fmaxy)).bounds
        pt = ref.representative_point()
        countries.append(
            {
                "code": code,
                "name": wm.countries[code].name,
                "status": res.status,
                "colour": wm.colour_of(code),
                "colourIndex": wm.colour_index(code),
                "cut": svg_path_data(cut, height),
                "orig": svg_path_data(orig, height),
                "added": svg_path_data(to_sheet(wm, res.added), height),
                "removed": svg_path_data(to_sheet(wm, gap), height),
                "bbox": [minx, height - maxy, maxx - minx, maxy - miny],
                "extent": _extent(orig.union(cut), height),
                "label": [pt.x, height - pt.y],
                "pieces": len(res.parts),
                "area": res.cut.area,
                "origArea": res.original.area,
                "addedArea": res.added.area,
                "removedArea": res.removed.area,
                "gapArea": gap.area,
                "dropped": res.dropped_parts,
                "droppedArea": res.dropped_area,
                "defect": res.defect_area,
                "notes": res.notes,
                "neighbours": sorted(neighbours.get(code, ())),
                "size": [cut.bounds[2] - cut.bounds[0], cut.bounds[3] - cut.bounds[1]]
                if not cut.is_empty
                else None,
            }
        )
    width, height = sheet_size(wm)
    cfg = wm.config
    return {
        "width": width,
        "height": height,
        "frame": svg_path_data(to_sheet(wm, wm.frame), height),
        "palette": cfg.palette,
        "settings": {
            "projection": cfg.projection,
            "resolution": cfg.resolution,
            "widthMm": cfg.width_mm,
            "toolDiameter": cfg.tool_diameter,
            "minArea": cfg.min_area_mm2,
            "nearMm": cfg.near_mm,
            "scale": round(wm.projection.scale_denominator),
        },
        "conflicts": {
            "border": wm.colouring.conflicts("border") if wm.colouring else [],
            "near": wm.colouring.conflicts("near") if wm.colouring else [],
        },
        "countries": countries,
    }


def write_viewer(wm: WorldMap, path: Path) -> Path:
    data = json.dumps(viewer_data(wm), separators=(",", ":"))
    html = TEMPLATE.replace("/*__DATA__*/null", data.replace("</", "<\\/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>World map – cut outline viewer</title>
<style>
  :root {
    --bg: #f6f7f9; --panel: #fff; --ink: #1d2430; --muted: #667085; --line: #d9dee5;
    --sea: #eaf2f8; --added: #d92d20; --removed: #1570ef; --accent: #344054;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
    color: var(--ink); background: var(--bg); }
  body { display: grid; grid-template-columns: 1fr 380px; grid-template-rows: auto 1fr; height: 100vh; }
  header { grid-column: 1 / -1; display: flex; gap: 24px; align-items: center; padding: 10px 16px;
    border-bottom: 1px solid var(--line); background: var(--panel); flex-wrap: wrap; }
  header h1 { font-size: 16px; margin: 0; font-weight: 600; }
  .stat { color: var(--muted); font-size: 13px; }
  .stat b { color: var(--ink); font-weight: 600; }
  .swatches { display: flex; gap: 10px; }
  .sw { display: flex; align-items: center; gap: 4px; font-size: 13px; color: var(--muted); }
  .sw i { width: 14px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid #0002; }
  #mapwrap { position: relative; overflow: hidden; }
  #map { width: 100%; height: 100%; display: block; cursor: grab; background: #fff; }
  #map.drag { cursor: grabbing; }
  .toolbar { position: absolute; left: 12px; top: 12px; display: flex; gap: 6px; flex-wrap: wrap;
    background: #fffe; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; }
  .toolbar label { font-size: 13px; display: flex; gap: 4px; align-items: center; cursor: pointer; }
  .toolbar button { font: inherit; font-size: 13px; padding: 2px 8px; border: 1px solid var(--line);
    background: #fff; border-radius: 6px; cursor: pointer; }
  .hint { position: absolute; left: 12px; bottom: 10px; font-size: 12px; color: var(--muted); }
  aside { border-left: 1px solid var(--line); background: var(--panel); display: flex; flex-direction: column; min-height: 0; }
  .search { padding: 10px 12px; border-bottom: 1px solid var(--line); display: flex; gap: 6px; }
  .search input, .search select { font: inherit; padding: 5px 8px; border: 1px solid var(--line); border-radius: 6px; }
  .search input { flex: 1; min-width: 0; }
  #detail { padding: 12px; border-bottom: 1px solid var(--line); }
  #detail h2 { margin: 0 0 4px; font-size: 16px; display: flex; gap: 8px; align-items: center; }
  #detail h2 i { width: 14px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid #0002; }
  #zoom { width: 100%; aspect-ratio: 4 / 3; border: 1px solid var(--line); border-radius: 6px; background: var(--sea); display: block; }
  .legend { display: flex; gap: 12px; flex-wrap: wrap; font-size: 12px; color: var(--muted); margin: 6px 0; }
  .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; margin-right: 4px;
    vertical-align: -1px; border-radius: 2px; background: var(--c); border: 1px solid #0003; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 6px; }
  td { padding: 2px 0; } td:last-child { text-align: right; font-variant-numeric: tabular-nums; }
  td:first-child { color: var(--muted); }
  .notes { font-size: 12px; color: var(--added); margin-top: 6px; }
  .badge { font-size: 11px; padding: 1px 6px; border-radius: 9px; background: #eef1f5; color: var(--muted); font-weight: 500; }
  .badge.omitted { background: #fee4e2; color: #b42318; } .badge.reduced { background: #fef0c7; color: #b54708; }
  #list { overflow: auto; flex: 1; min-height: 0; }
  #list div { padding: 4px 12px; cursor: pointer; display: flex; gap: 8px; align-items: center; font-size: 13px; }
  #list div:hover { background: #f2f4f7; } #list div.sel { background: #e8eefc; }
  #list i { width: 10px; height: 10px; border-radius: 2px; flex: none; border: 1px solid #0002; }
  #list .code { color: var(--muted); font-size: 12px; margin-left: auto; }
  .neigh a { color: var(--accent); cursor: pointer; text-decoration: underline dotted; margin-right: 6px; }
  path.piece { stroke: #333; stroke-width: 0.25; vector-effect: non-scaling-stroke; }
  path.piece:hover { filter: brightness(0.85); }
  path.piece.sel { stroke: #000; stroke-width: 2; }
</style>
</head>
<body>
<header>
  <h1>World map – cut outlines</h1>
  <div class="stat" id="stats"></div>
  <div class="swatches" id="swatches"></div>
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
  <div class="hint">Scroll to zoom · drag to pan · click a country to inspect · map units are mm</div>
</div>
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
const D = /*__DATA__*/null;
const NS = "http://www.w3.org/2000/svg";
const byCode = Object.fromEntries(D.countries.map(c => [c.code, c]));
const $ = id => document.getElementById(id);
const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};
const fmt = (n, d = 1) => n.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
const S = D.settings;

// ---- header
const counts = { ok: 0, reduced: 0, omitted: 0 };
D.countries.forEach(c => counts[c.status]++);
$("stats").innerHTML =
  `<b>${S.projection}</b> · ${fmt(D.width, 0)} × ${fmt(D.height, 0)} mm · 1:${S.scale.toLocaleString()} · ` +
  `cutter <b>${S.toolDiameter} mm</b> · ${S.resolution} data · ` +
  `${counts.ok} ok, ${counts.reduced} reduced, <b>${counts.omitted} omitted</b>` +
  (D.conflicts.border.length ? ` · <b style="color:var(--added)">${D.conflicts.border.length} colour clashes</b>` : "");
D.palette.forEach((col, i) => {
  const n = D.countries.filter(c => c.colourIndex === i).length;
  $("swatches").insertAdjacentHTML("beforeend", `<span class="sw"><i style="background:${col}"></i>${i + 1}: ${n}</span>`);
});

// ---- main map
const map = $("map");
const full = [0, 0, D.width, D.height];
let vb = [...full];
const setVB = () => map.setAttribute("viewBox", vb.join(" "));
setVB();
el("path", { d: D.frame, fill: "#eaf2f8", stroke: "#9ab", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, map);
const gCut = el("g", {}, map), gChanges = el("g", { display: "none" }, map),
      gOrig = el("g", { display: "none", fill: "none", stroke: "#000", "stroke-width": 0.6,
                        "stroke-dasharray": "3 2", "vector-effect": "non-scaling-stroke" }, map),
      gOmit = el("g", {}, map), gLab = el("g", { display: "none", "font-size": 3, "text-anchor": "middle",
                        "dominant-baseline": "middle", fill: "#222", "pointer-events": "none" }, map);
const pieceEls = {};
for (const c of D.countries) {
  if (c.cut) {
    const p = el("path", { d: c.cut, fill: c.colour || "#ccc", "fill-rule": "evenodd", class: "piece" }, gCut);
    el("title", {}, p).textContent = `${c.name} (${c.code})`;
    p.addEventListener("click", () => select(c.code));
    pieceEls[c.code] = p;
    el("text", { x: c.label[0], y: c.label[1] }, gLab).textContent = c.code;
  } else {
    const m = el("circle", { cx: c.label[0], cy: c.label[1], r: 4, fill: "none", stroke: "#d92d20",
                             "stroke-width": 1.5, "vector-effect": "non-scaling-stroke", style: "cursor:pointer" }, gOmit);
    el("title", {}, m).textContent = `${c.name} (${c.code}) – omitted`;
    m.addEventListener("click", () => select(c.code));
  }
  if (c.orig) el("path", { d: c.orig }, gOrig);
  if (c.added) el("path", { d: c.added, fill: "#d92d20" }, gChanges);
  if (c.removed) el("path", { d: c.removed, fill: "#1570ef" }, gChanges);
}
const toggle = (id, g) => $(id).addEventListener("change", e => g.setAttribute("display", e.target.checked ? "inline" : "none"));
toggle("tCut", gCut); toggle("tOrig", gOrig); toggle("tChanges", gChanges); toggle("tOmitted", gOmit); toggle("tLabels", gLab);

// pan / zoom
const toMap = (evt) => {
  const r = map.getBoundingClientRect();
  const s = Math.max(vb[2] / r.width, vb[3] / r.height);
  const ox = vb[0] + (vb[2] - r.width * s) / 2, oy = vb[1] + (vb[3] - r.height * s) / 2;
  return [ox + (evt.clientX - r.left) * s, oy + (evt.clientY - r.top) * s, s];
};
map.addEventListener("wheel", e => {
  e.preventDefault();
  const [mx, my] = toMap(e);
  const k = Math.exp(e.deltaY * 0.0015);
  const w = Math.min(full[2] * 1.5, Math.max(5, vb[2] * k));
  const f = w / vb[2];
  vb = [mx - (mx - vb[0]) * f, my - (my - vb[1]) * f, vb[2] * f, vb[3] * f];
  setVB();
}, { passive: false });
let drag = null;
map.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, vb: [...vb], moved: false }; });
window.addEventListener("pointermove", e => {
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 4) return;
  drag.moved = true; map.classList.add("drag");
  const [, , s] = toMap(e);
  vb = [drag.vb[0] - dx * s, drag.vb[1] - dy * s, vb[2], vb[3]];
  setVB();
});
window.addEventListener("pointerup", () => { map.classList.remove("drag"); setTimeout(() => drag = null, 0); });
map.addEventListener("click", e => { if (drag && drag.moved) e.stopPropagation(); }, true);
$("reset").onclick = () => { vb = [...full]; setVB(); };

// ---- list
const list = $("list");
const sorted = [...D.countries].sort((a, b) => a.name.localeCompare(b.name));
function renderList() {
  const q = $("q").value.trim().toLowerCase(), f = $("filter").value;
  list.innerHTML = "";
  for (const c of sorted) {
    if (f && c.status !== f) continue;
    if (q && !c.name.toLowerCase().includes(q) && !c.code.toLowerCase().includes(q)) continue;
    const row = document.createElement("div");
    row.dataset.code = c.code;
    if (c.code === current) row.className = "sel";
    row.innerHTML = `<i style="background:${c.colour || "transparent"}"></i>${c.name}` +
      (c.status !== "ok" ? ` <span class="badge ${c.status}">${c.status}</span>` : "") +
      `<span class="code">${c.code}</span>`;
    row.onclick = () => select(c.code);
    list.appendChild(row);
  }
}
$("q").addEventListener("input", renderList);
$("filter").addEventListener("change", renderList);

// ---- detail
let current = null;
function select(code) {
  const c = byCode[code];
  if (current && pieceEls[current]) pieceEls[current].classList.remove("sel");
  current = code;
  if (pieceEls[code]) { pieceEls[code].classList.add("sel"); gCut.appendChild(pieceEls[code]); }
  renderList();
  const sel = list.querySelector(".sel"); if (sel) sel.scrollIntoView({ block: "nearest" });

  const [x, y, w, h] = c.bbox;
  const pad = Math.max(w, h) * 0.08 + S.toolDiameter * 2;
  // fit 4:3
  let vw = w + 2 * pad, vh = h + 2 * pad;
  if (vw / vh > 4 / 3) vh = vw * 3 / 4; else vw = vh * 4 / 3;
  const cx = x + w / 2, cy = y + h / 2;
  const zb = [cx - vw / 2, cy - vh / 2, vw, vh];
  const sizeTxt = c.size ? `${fmt(c.size[0])} × ${fmt(c.size[1])} mm` : "–";
  $("detail").innerHTML = `
    <h2><i style="background:${c.colour || "transparent"}"></i>${c.name} <span class="badge ${c.status}">${c.status}</span></h2>
    <div class="stat">${c.code}${c.colourIndex != null ? ` · colour ${c.colourIndex + 1}` : ""} · ${sizeTxt}</div>
    <svg id="zoom" viewBox="${zb.join(" ")}" xmlns="${NS}"></svg>
    <div class="legend">
      <span style="--c:${c.colour || "#ccc"}">cut outline</span>
      <span style="--c:#fff">original (dashed)</span>
      <span style="--c:var(--added)">added</span>
      <span style="--c:var(--removed)">gap (no piece covers it)</span>
      <span style="--c:transparent">○ cutter Ø${S.toolDiameter}</span>
    </div>
    <div class="legend">
      <label><input type="checkbox" id="zCut" checked> cut</label>
      <label><input type="checkbox" id="zOrig" checked> original</label>
      <label><input type="checkbox" id="zChg" checked> changes</label>
      <label><input type="checkbox" id="zNb" checked> neighbours</label>
    </div>
    <table>
      <tr><td>Pieces</td><td>${c.pieces}</td></tr>
      <tr><td>Area original → cut</td><td>${fmt(c.origArea)} → ${fmt(c.area)} mm²</td></tr>
      <tr><td>Added / removed</td><td>${fmt(c.addedArea, 2)} / ${fmt(c.removedArea, 2)} mm²</td></tr>
      <tr><td>Removed land left as gap</td><td>${fmt(c.gapArea, 2)} mm²</td></tr>
      <tr><td>Small pieces dropped</td><td>${c.dropped} (${fmt(c.droppedArea)} mm²)</td></tr>
      <tr><td>Uncuttable remainder</td><td>${fmt(c.defect, 3)} mm²</td></tr>
    </table>
    ${c.notes.length ? `<div class="notes">${c.notes.join("<br>")}</div>` : ""}
    ${c.neighbours.length ? `<div class="stat neigh" style="margin-top:6px">Neighbours: ${c.neighbours.map(n =>
      `<a data-code="${n}" title="${byCode[n].name}">${n}</a>`).join("")}</div>` : ""}`;
  $("detail").querySelectorAll(".neigh a").forEach(a => a.onclick = () => select(a.dataset.code));

  const z = $("zoom");
  const nb = el("g", { opacity: 0.35 }, z);
  for (const o of D.countries) {
    if (o.code === code || !o.cut) continue;
    const [ox, oy, ow, oh] = o.extent;
    if (ox > zb[0] + zb[2] || oy > zb[1] + zb[3] || ox + ow < zb[0] || oy + oh < zb[1]) continue;
    el("path", { d: o.cut, fill: o.colour || "#ccc", "fill-rule": "evenodd", stroke: "#333",
                 "stroke-width": 0.5, "vector-effect": "non-scaling-stroke" }, nb);
  }
  const gc = el("g", {}, z);
  if (c.cut) el("path", { d: c.cut, fill: c.colour || "#ccc", "fill-rule": "evenodd", stroke: "#111",
                          "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, gc);
  const gch = el("g", {}, z);
  if (c.added) el("path", { d: c.added, fill: "#d92d20", opacity: 0.85 }, gch);
  if (c.removed) el("path", { d: c.removed, fill: "#1570ef", opacity: 0.85 }, gch);
  const go = el("g", {}, z);
  if (c.orig) el("path", { d: c.orig, fill: "none", stroke: "#000", "stroke-width": 1.2,
                           "stroke-dasharray": "4 3", "vector-effect": "non-scaling-stroke" }, go);
  // cutter for scale, bottom-left
  const r = S.toolDiameter / 2;
  el("circle", { cx: zb[0] + r + vw * 0.03, cy: zb[1] + vh - r - vh * 0.03, r, fill: "#fff8", stroke: "#000",
                 "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, z);
  const zt = (id, g) => $(id).addEventListener("change", e => g.setAttribute("display", e.target.checked ? "inline" : "none"));
  zt("zCut", gc); zt("zOrig", go); zt("zChg", gch); zt("zNb", nb);
}
renderList();
const start = new URLSearchParams(location.hash.slice(1)).get("c");
if (start && byCode[start]) select(start);
</script>
</body>
</html>
"""
