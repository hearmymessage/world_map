"""Matplotlib views: whole map, and before/after for a single country."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, PathPatch
from matplotlib.path import Path as MplPath
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

from .cutting import polygons
from .pipeline import WorldMap

ADDED = "#d92d20"
REMOVED = "#1570ef"


def geom_patch(geom: BaseGeometry, **kwargs) -> PathPatch | None:
    verts, codes = [], []
    for poly in polygons(geom):
        for ring in [poly.exterior, *poly.interiors]:
            pts = list(ring.coords)
            verts.extend(pts)
            codes.extend([MplPath.MOVETO] + [MplPath.LINETO] * (len(pts) - 2) + [MplPath.CLOSEPOLY])
    if not verts:
        return None
    return PathPatch(MplPath(verts, codes), **kwargs)


def _add(ax, geom, **kwargs):
    patch = geom_patch(geom, **kwargs)
    if patch is not None:
        ax.add_patch(patch)


def _finish(fig, save: Path | None):
    if save:
        save.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save, dpi=200, bbox_inches="tight")
        print(f"Wrote {save}")
    else:
        plt.show()
    plt.close(fig)


def plot_world(wm: WorldMap, show: str = "cut", save: Path | None = None) -> None:
    """Whole map. ``show``: 'cut', 'original' or 'both'."""
    fig, ax = plt.subplots(figsize=(16, 8.5))
    _add(ax, wm.frame, facecolor="#eaf2f8", edgecolor="#99aabb", lw=0.6)
    for code, res in wm.results.items():
        if show in ("cut", "both"):
            _add(ax, res.cut, facecolor=wm.colour_of(code) or "#cccccc", edgecolor="#333", lw=0.2)
        if show in ("original", "both"):
            face = "none" if show == "both" else (wm.colour_of(code) or "#cccccc")
            _add(ax, res.original, facecolor=face, edgecolor="#000", lw=0.2,
                 linestyle="--" if show == "both" else "-")
    omitted = [r for r in wm.results.values() if r.cut.is_empty]
    if show != "original" and omitted:
        pts = [r.original.representative_point() for r in omitted]
        ax.scatter([p.x for p in pts], [p.y for p in pts], s=12, facecolors="none",
                   edgecolors=ADDED, linewidths=0.8, label=f"omitted ({len(omitted)})")
        ax.legend(loc="lower left")
    cfg = wm.config
    ax.set_title(
        f"{cfg.projection} · {cfg.width_mm:g} mm wide (1:{wm.projection.scale_denominator:,.0f}) · "
        f"cutter Ø{cfg.tool_diameter:g} mm"
    )
    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.set_xlabel("mm")
    _finish(fig, save)


def plot_country(wm: WorldMap, code: str, save: Path | None = None) -> None:
    """Original vs cut outline for one country, with neighbours for context."""
    res = wm.results[code]
    name = wm.countries[code].name
    colour = wm.colour_of(code) or "#cccccc"
    r = wm.config.tool_diameter / 2

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), sharex=True, sharey=True)
    minx, miny, maxx, maxy = res.focus_bounds()
    pad = max(maxx - minx, maxy - miny) * 0.08 + 4 * r

    for other, ores in wm.results.items():
        if other == code:
            continue
        ob = ores.original.bounds
        if ob[0] > maxx + pad or ob[2] < minx - pad or ob[1] > maxy + pad or ob[3] < miny - pad:
            continue
        _add(ax1, ores.original, facecolor="#e4e7ec", edgecolor="#98a2b3", lw=0.4)
        _add(ax2, ores.cut, facecolor=wm.colour_of(other) or "#e4e7ec", edgecolor="#475467",
             lw=0.5, alpha=0.55)

    _add(ax1, res.original, facecolor=colour, edgecolor="#000", lw=0.8)
    ax1.set_title(f"Before: projected outline ({res.original.area:,.1f} mm²)")

    gap = wm.gap(code)
    _add(ax2, res.cut, facecolor=colour, edgecolor="#000", lw=0.8)
    _add(ax2, res.added, facecolor=ADDED, edgecolor="none", alpha=0.9)
    _add(ax2, gap, facecolor=REMOVED, edgecolor="none", alpha=0.9)
    _add(ax2, res.original, facecolor="none", edgecolor="#000", lw=0.6, linestyle="--")
    given = res.removed.area - gap.area
    ax2.set_title(
        f"After: cut outline ({res.cut.area:,.1f} mm², {len(res.parts)} pieces), dashed = original\n"
        f"red = added {res.added.area:,.2f} mm² · blue = gap {gap.area:,.2f} mm² · "
        f"{given:,.2f} mm² given to neighbours"
    )

    for ax in (ax1, ax2):
        ax.set_aspect("equal")
        ax.set_xlim(minx - pad, maxx + pad)
        ax.set_ylim(miny - pad, maxy + pad)
        ax.add_patch(Circle((minx - pad + 1.5 * r, miny - pad + 1.5 * r), r,
                            facecolor="white", edgecolor="black", lw=0.8))
        ax.set_xlabel("mm")
        ax.grid(True, lw=0.3, alpha=0.4)
    status = res.status + (f" – {'; '.join(res.notes)}" if res.notes else "")
    off_view = sum(
        1 for p in res.parts + [q for q in polygons(res.original)]
        if not p.intersects(box(minx - pad, miny - pad, maxx + pad, maxy + pad))
    )
    extra = f" · {off_view} outlying parts not shown" if off_view else ""
    fig.suptitle(f"{name} ({code}) · cutter Ø{wm.config.tool_diameter:g} mm (circle, lower left) · "
                 f"{status}{extra}")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    _finish(fig, save)
