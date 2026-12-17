"""Glue: load -> project -> make cuttable -> colour."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from .colouring import DEFAULT_PALETTE, Colouring, assign_colours
from .cutting import CutResult, CutSettings, make_cuttable
from .data import Country, load_countries
from .projection import MapProjection


@dataclass
class MapConfig:
    data_dir: Path = Path("data")
    resolution: str = "50m"
    projection: str = "natural-earth"
    width_mm: float = 2500.0
    tool_diameter: float = 6.35
    min_area_mm2: float = 8.0
    near_mm: float = 3.0
    palette: list[str] = field(default_factory=lambda: list(DEFAULT_PALETTE))
    exclude: set[str] = field(default_factory=set)

    def cut_settings(self) -> CutSettings:
        return CutSettings(tool_diameter=self.tool_diameter, min_area_mm2=self.min_area_mm2)


@dataclass
class WorldMap:
    config: MapConfig
    projection: MapProjection
    countries: dict[str, Country]
    results: dict[str, CutResult]
    colouring: Colouring | None
    frame: Polygon

    def colour_of(self, code: str) -> str | None:
        if self.colouring is None or code not in self.colouring.colours:
            return None
        return self.config.palette[self.colouring.colours[code]]

    def colour_index(self, code: str) -> int | None:
        if self.colouring is None:
            return None
        return self.colouring.colours.get(code)

    def gap(self, code: str) -> BaseGeometry:
        """Land removed from this country that no other piece covers either
        (it will show as a gap on the finished map)."""
        res = self.results[code]
        removed = res.removed
        if removed.is_empty:
            return removed
        others = [
            r.cut for k, r in self.results.items()
            if k != code and not r.cut.is_empty and r.cut.intersects(removed)
        ]
        return removed.difference(shapely.union_all(others)) if others else removed

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.frame.bounds


def build(
    config: MapConfig,
    only: set[str] | None = None,
    colour: bool = True,
    prefer_colours: dict[str, int] | None = None,
) -> WorldMap:
    """Run the full pipeline. ``only`` restricts the (slow) cut step to those
    countries and their neighbours, for quick inspection. ``prefer_colours``
    keeps colours from another run where possible."""
    countries = {c.code: c for c in load_countries(config.data_dir, config.resolution, config.exclude)}
    if only:
        missing = {c for c in only if c not in countries}
        if missing:
            raise KeyError(f"unknown country code(s): {', '.join(sorted(missing))}")
    projection = MapProjection(config.projection, config.width_mm)
    original = {code: projection.project(c.geometry) for code, c in countries.items()}
    results = make_cuttable(original, config.cut_settings(), only=only)
    note_absorbed(results)
    colouring = None
    if colour:
        colouring = assign_colours(
            {k: r.cut for k, r in results.items()},
            n_colours=len(config.palette),
            near_mm=config.near_mm,
            original=original,
            prefer=prefer_colours,
        )
    return WorldMap(
        config=config,
        projection=projection,
        countries=countries,
        results=results,
        colouring=colouring,
        frame=projection.frame(),
    )


def note_absorbed(results: dict[str, CutResult], min_share: float = 0.05) -> None:
    """For omitted countries, record which neighbours' pieces now cover their
    land, so that is visible in the reports (it can be politically
    significant, e.g. a disputed territory absorbed by a neighbour)."""
    for code, res in results.items():
        if not res.cut.is_empty or res.original.area == 0:
            continue
        covered = []
        for other, ores in results.items():
            if other == code or ores.cut.is_empty or not ores.cut.intersects(res.original):
                continue
            area = ores.cut.intersection(res.original).area
            if area >= min_share * res.original.area:
                covered.append((area, other))
        if covered:
            parts = ", ".join(f"{o} {a / res.original.area:.0%}" for a, o in sorted(covered, reverse=True))
            res.notes.append(f"its area is now covered by: {parts}")
