"""Download and load Natural Earth admin-0 country boundaries."""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import shapely
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

NATURAL_EARTH_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/"
    "geojson/ne_{res}_admin_0_countries.geojson"
)
RESOLUTIONS = ("10m", "50m", "110m")


@dataclass
class Country:
    """One country (Natural Earth admin-0 feature)."""

    code: str  # ADM0_A3: always populated and unique (ISO_A3 is -99 for some)
    name: str
    geometry: BaseGeometry
    properties: dict = field(default_factory=dict, repr=False)


def dataset_path(data_dir: Path, resolution: str) -> Path:
    return data_dir / "raw" / f"ne_{resolution}_admin_0_countries.geojson"


def download(data_dir: Path, resolution: str = "50m", force: bool = False) -> Path:
    """Download the Natural Earth GeoJSON (cached in ``data_dir/raw``)."""
    if resolution not in RESOLUTIONS:
        raise ValueError(f"resolution must be one of {RESOLUTIONS}")
    path = dataset_path(data_dir, resolution)
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    url = NATURAL_EARTH_URL.format(res=resolution)
    print(f"Downloading {url}")
    tmp = path.with_suffix(".part")
    with urllib.request.urlopen(url) as resp, open(tmp, "wb") as fh:
        while chunk := resp.read(1 << 16):
            fh.write(chunk)
    tmp.rename(path)
    return path


def load_countries(
    data_dir: Path,
    resolution: str = "50m",
    exclude: set[str] | None = None,
    include: set[str] | None = None,
) -> list[Country]:
    """Load countries as lon/lat shapely geometries, downloading if needed."""
    path = download(data_dir, resolution)
    with open(path, encoding="utf-8") as fh:
        collection = json.load(fh)

    exclude = {c.upper() for c in exclude or ()}
    include = {c.upper() for c in include or ()} or None
    countries = []
    for feature in collection["features"]:
        props = feature["properties"]
        code = props["ADM0_A3"]
        if code in exclude or (include is not None and code not in include):
            continue
        geom = shapely.make_valid(shape(feature["geometry"]))
        countries.append(Country(code=code, name=props["NAME"], geometry=geom, properties=props))
    countries.sort(key=lambda c: c.code)
    return countries
