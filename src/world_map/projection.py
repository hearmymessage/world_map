"""Project lon/lat geometry onto a flat map measured in millimetres."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry.base import BaseGeometry

PROJECTIONS = {
    "natural-earth": "+proj=natearth",
    "natural-earth-2": "+proj=natearth2",
    "equal-earth": "+proj=eqearth",
    "robinson": "+proj=robin",
}


@dataclass
class MapProjection:
    """Projects WGS84 lon/lat to map millimetres (y up, origin at map centre).

    The scale is chosen so that the full projection frame (longitude -180..180
    along the equator, the widest line for these pseudo-cylindrical
    projections) measures ``width_mm``.
    """

    name: str = "natural-earth"
    width_mm: float = 2500.0
    densify_deg: float = 0.5

    def __post_init__(self) -> None:
        if self.name not in PROJECTIONS:
            raise ValueError(f"projection must be one of {sorted(PROJECTIONS)}")
        crs = CRS.from_proj4(f"{PROJECTIONS[self.name]} +lon_0=0 +datum=WGS84 +units=m +no_defs")
        self._tf = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        x_edge, _ = self._tf.transform(180.0, 0.0)
        self.frame_width_m = 2 * abs(x_edge)
        self.scale = self.width_mm / self.frame_width_m  # mm per projected metre

    def _project_coords(self, coords: np.ndarray) -> np.ndarray:
        x, y = self._tf.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([np.asarray(x) * self.scale, np.asarray(y) * self.scale])

    def project(self, geom: BaseGeometry) -> BaseGeometry:
        """Project a lon/lat geometry to mm. Long edges are densified first so
        that straight lines in lon/lat (e.g. meridian borders) curve correctly."""
        if self.densify_deg:
            geom = shapely.segmentize(geom, self.densify_deg)
        return shapely.make_valid(shapely.transform(geom, self._project_coords))

    def frame(self, step_deg: float = 1.0) -> shapely.Polygon:
        """The outline of the whole projected globe (the map's 'sphere')."""
        lats = np.arange(-90.0, 90.0 + step_deg / 2, step_deg)
        east = np.column_stack([np.full_like(lats, 180.0), lats])
        west = np.column_stack([np.full_like(lats, -180.0), lats[::-1]])
        ring = self._project_coords(np.vstack([east, west]))
        return shapely.Polygon(ring)

    @property
    def scale_denominator(self) -> float:
        """Approximate map scale (1:N) along the equator."""
        return 1000.0 / self.scale
