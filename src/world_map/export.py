"""Write the map as SVG and DXF, plus one DXF per country and a manifest.

All output is in millimetres. The whole-map coordinate system has its origin
at the lower-left corner of the projection frame (so everything is positive);
SVG flips y as usual.
"""

from __future__ import annotations

import csv
import zipfile
import re
import unicodedata
from pathlib import Path
from xml.sax.saxutils import escape

import ezdxf
from ezdxf import units
from shapely import affinity
from shapely.geometry.base import BaseGeometry

from .cutting import polygons
from .pipeline import WorldMap


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def to_sheet(wm: WorldMap, geom: BaseGeometry) -> BaseGeometry:
    """Map coordinates -> sheet coordinates (lower-left of frame at 0,0)."""
    minx, miny, _, _ = wm.bounds
    return affinity.translate(geom, -minx, -miny)


def sheet_size(wm: WorldMap) -> tuple[float, float]:
    minx, miny, maxx, maxy = wm.bounds
    return maxx - minx, maxy - miny


# --------------------------------------------------------------------- SVG


def svg_path_data(geom: BaseGeometry, height: float, precision: int = 2) -> str:
    """SVG path data for (multi)polygons in sheet coords, flipping y."""
    out = []
    for poly in polygons(geom):
        for ring in [poly.exterior, *poly.interiors]:
            pts = list(ring.coords)[:-1]
            if len(pts) < 3:
                continue
            body = " ".join(f"{x:.{precision}f},{height - y:.{precision}f}" for x, y in pts)
            out.append(f"M{body}Z")
    return "".join(out)


def write_svg(wm: WorldMap, path: Path, include_original: bool = True) -> Path:
    width, height = sheet_size(wm)
    frame = svg_path_data(to_sheet(wm, wm.frame), height)

    def layer(layer_id: str, label: str, body: list[str], extra: str = "") -> str:
        return (
            f'<g id="{layer_id}" inkscape:groupmode="layer" inkscape:label="{label}"{extra}>\n'
            + "\n".join(body)
            + "\n</g>"
        )

    cut, orig, labels = [], [], []
    for code, res in sorted(wm.results.items()):
        name = escape(wm.countries[code].name)
        if not res.cut.is_empty:
            fill = wm.colour_of(code) or "#cccccc"
            d = svg_path_data(to_sheet(wm, res.cut), height)
            cut.append(
                f'<path id="cut-{code}" d="{d}" fill="{fill}" fill-rule="evenodd">'
                f"<title>{name} ({code})</title></path>"
            )
            pt = to_sheet(wm, res.cut).representative_point()
            labels.append(
                f'<text x="{pt.x:.1f}" y="{height - pt.y:.1f}">{escape(code)}</text>'
            )
        if include_original and not res.original.is_empty:
            d = svg_path_data(to_sheet(wm, res.original), height)
            orig.append(f'<path id="orig-{code}" d="{d}"><title>{name} ({code})</title></path>')

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        f'width="{width:.2f}mm" height="{height:.2f}mm" viewBox="0 0 {width:.2f} {height:.2f}">',
        f"<title>World map {wm.config.projection}, {wm.config.width_mm:g} mm wide, "
        f"cutter {wm.config.tool_diameter:g} mm</title>",
        layer("frame", "Frame", [f'<path d="{frame}" fill="#f4f8fb" stroke="#9ab" stroke-width="0.5"/>']),
        layer("cut", "Cut outlines (coloured)", cut, ' stroke="#333" stroke-width="0.2"'),
    ]
    if include_original:
        parts.append(
            layer(
                "original",
                "Original outlines",
                orig,
                ' fill="none" stroke="#000" stroke-width="0.15" stroke-dasharray="0.6 0.4" display="none"',
            )
        )
    parts.append(
        layer(
            "labels",
            "Labels",
            labels,
            ' font-family="sans-serif" font-size="3" text-anchor="middle" '
            'dominant-baseline="middle" fill="#222"',
        )
    )
    parts.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# --------------------------------------------------------------------- DXF


def hex_to_rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _new_dxf() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    doc.header["$MEASUREMENT"] = 1  # metric
    return doc


def _add_layer(doc, name: str, hex_colour: str | None = None, aci: int = 7):
    layer = doc.layers.add(name, color=aci)
    if hex_colour:
        layer.rgb = hex_to_rgb(hex_colour)
    return layer


def _add_polygons(msp, geom: BaseGeometry, layer: str) -> int:
    n = 0
    for poly in polygons(geom):
        for ring in [poly.exterior, *poly.interiors]:
            pts = list(ring.coords)[:-1]
            if len(pts) >= 3:
                msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
                n += 1
    return n


def colour_layer_name(wm: WorldMap, index: int) -> str:
    return f"CUT_COLOUR_{index + 1}"


def write_world_dxf(wm: WorldMap, path: Path, include_original: bool = False) -> Path:
    doc = _new_dxf()
    msp = doc.modelspace()
    for i, hex_colour in enumerate(wm.config.palette):
        _add_layer(doc, colour_layer_name(wm, i), hex_colour)
    _add_layer(doc, "CUT_UNCOLOURED")
    _add_layer(doc, "FRAME", aci=8)
    _add_layer(doc, "LABELS", aci=8)
    if include_original:
        _add_layer(doc, "ORIGINAL", aci=1).off()

    _add_polygons(msp, to_sheet(wm, wm.frame), "FRAME")
    for code, res in sorted(wm.results.items()):
        idx = wm.colour_index(code)
        layer = colour_layer_name(wm, idx) if idx is not None else "CUT_UNCOLOURED"
        sheet = to_sheet(wm, res.cut)
        _add_polygons(msp, sheet, layer)
        if not res.cut.is_empty:
            pt = sheet.representative_point()
            msp.add_text(code, height=2.5, dxfattribs={"layer": "LABELS"}).set_placement(
                (pt.x, pt.y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER
            )
        if include_original:
            _add_polygons(msp, to_sheet(wm, res.original), "ORIGINAL")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(path)
    return path


def country_filename(wm: WorldMap, code: str) -> str:
    return f"{code}_{slug(wm.countries[code].name)}.dxf"


def write_country_dxfs(
    wm: WorldMap, directory: Path, include_original: bool = False, keep_position: bool = False
) -> dict[str, tuple[float, float]]:
    """One DXF per country (layer CUT). Each file is moved so its lower-left
    corner is at 0,0 unless ``keep_position``; the offsets are returned."""
    directory.mkdir(parents=True, exist_ok=True)
    offsets = {}
    for code, res in sorted(wm.results.items()):
        if res.cut.is_empty:
            continue
        sheet = to_sheet(wm, res.cut)
        minx, miny, _, _ = sheet.bounds
        dx, dy = (0.0, 0.0) if keep_position else (-minx, -miny)
        offsets[code] = (minx, miny)
        doc = _new_dxf()
        msp = doc.modelspace()
        _add_layer(doc, "CUT", wm.colour_of(code))
        _add_polygons(msp, affinity.translate(sheet, dx, dy), "CUT")
        if include_original:
            _add_layer(doc, "ORIGINAL", aci=1)
            orig = affinity.translate(to_sheet(wm, res.original), dx, dy)
            _add_polygons(msp, orig, "ORIGINAL")
        doc.saveas(directory / country_filename(wm, code))
    return offsets


# --------------------------------------------------------------------- manifest


def write_manifest(wm: WorldMap, path: Path, offsets: dict[str, tuple[float, float]]) -> Path:
    fields = [
        "code", "name", "status", "colour_index", "colour", "pieces", "area_mm2",
        "width_mm", "height_mm", "sheet_x_mm", "sheet_y_mm", "dropped_pieces",
        "dropped_area_mm2", "added_area_mm2", "removed_area_mm2", "gap_area_mm2", "uncuttable_area_mm2",
        "file", "notes",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for code, res in sorted(wm.results.items()):
            idx = wm.colour_index(code)
            row = {
                "code": code,
                "name": wm.countries[code].name,
                "status": res.status,
                "colour_index": "" if idx is None else idx + 1,
                "colour": wm.colour_of(code) or "",
                "pieces": len(res.parts),
                "area_mm2": f"{res.cut.area:.1f}",
                "dropped_pieces": res.dropped_parts,
                "dropped_area_mm2": f"{res.dropped_area:.1f}",
                "added_area_mm2": f"{res.added.area:.2f}",
                "removed_area_mm2": f"{res.removed.area:.2f}",
                "gap_area_mm2": f"{wm.gap(code).area:.2f}",
                "uncuttable_area_mm2": f"{res.defect_area:.3f}",
                "notes": "; ".join(res.notes),
            }
            if not res.cut.is_empty:
                minx, miny, maxx, maxy = res.cut.bounds
                ox, oy = offsets.get(code, (0.0, 0.0))
                row.update(
                    width_mm=f"{maxx - minx:.1f}",
                    height_mm=f"{maxy - miny:.1f}",
                    sheet_x_mm=f"{ox:.2f}",
                    sheet_y_mm=f"{oy:.2f}",
                    file=f"countries/{country_filename(wm, code)}",
                )
            w.writerow(row)
    return path


def write_country_zip(directory: Path, path: Path) -> Path:
    """Zip the per-country DXF files (handy as a single download)."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(directory.glob("*.dxf")):
            zf.write(f, arcname=f"countries/{f.name}")
    return path
