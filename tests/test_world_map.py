import math

import pytest
import shapely
from shapely.geometry import Point, Polygon, box

from world_map.colouring import assign_colours
from world_map.cutting import CutSettings, closing, defect, make_cuttable, polygons
from world_map.projection import MapProjection

R = 3.175


def zigzag_border_pair():
    """Two 'countries' sharing a zig-zag border with sharp teeth, plus sea above."""
    teeth = [(x, 0 if i % 2 == 0 else 6) for i, x in enumerate(range(0, 61, 5))]
    left = Polygon([(0, -40), *teeth, (60, -40)])
    right = Polygon([(0, 40), *[(x, y) for x, y in reversed(teeth)], (60, 40)][::-1])
    return {"AAA": shapely.make_valid(left), "BBB": shapely.make_valid(right)}


def test_closing_rounds_inside_corner_only():
    l_shape = Polygon([(0, 0), (40, 0), (40, 20), (20, 20), (20, 40), (0, 40)])
    closed = closing(l_shape, R)
    # The inside corner at (20, 20) gets filled; outside corners stay sharp.
    assert closed.area > l_shape.area
    assert closed.contains(Point(20.3, 20.3))
    assert closed.distance(Point(40, 0)) < 0.1  # (polygonal arcs clip it by <0.1 mm)
    assert defect(closed, R).is_empty


def test_pieces_fit_and_are_cuttable():
    results = make_cuttable(zigzag_border_pair(), CutSettings(tool_diameter=2 * R))
    a, b = results["AAA"].cut, results["BBB"].cut
    assert a.intersection(b).area < 1e-3, "pieces must not overlap"
    for res in results.values():
        assert res.defect_area < 0.05, f"{res.code} has uncuttable inside corners"
    # Teeth are 5 mm wide, below the 6.35 mm cutter, so the border is smoothed,
    # but the land should still be almost entirely covered by the two pieces.
    land = shapely.union_all(list(zigzag_border_pair().values()))
    assert land.difference(a.union(b)).area < 0.02 * land.area


def test_coastline_detail_is_kept_for_islands():
    island = Point(0, 0).buffer(4)  # 8 mm island, only sea around it
    results = make_cuttable({"ISL": island}, CutSettings())
    assert results["ISL"].cut.area == pytest.approx(island.area, rel=0.01)


def test_tiny_pieces_dropped():
    results = make_cuttable({"TNY": box(0, 0, 2, 2)}, CutSettings(min_area_mm2=8))
    assert results["TNY"].status == "omitted"
    assert results["TNY"].dropped_parts == 1


def test_narrow_enclave_is_omitted_and_reported():
    outer = box(0, 0, 60, 60).difference(box(28, 10, 31, 50))
    enclave = box(28, 10, 31, 50)  # 3 mm wide, narrower than the cutter
    results = make_cuttable({"OUT": outer, "ENC": enclave}, CutSettings())
    assert results["ENC"].cut.is_empty
    assert all(len(p.interiors) == 0 for p in polygons(results["OUT"].cut))


def test_colouring_wheel_graph_has_no_conflicts():
    # A hub surrounded by an odd ring of 5 needs 4 colours.
    hub = Point(0, 0).buffer(10)
    geoms = {"HUB": hub}
    for i in range(5):
        a0, a1 = 2 * math.pi * i / 5, 2 * math.pi * (i + 1) / 5
        wedge = Polygon([(0, 0), (30 * math.cos(a0), 30 * math.sin(a0)),
                         (30 * math.cos(a1), 30 * math.sin(a1))]).difference(hub)
        geoms[f"W{i}"] = wedge
    col = assign_colours(geoms, n_colours=5, near_mm=0)
    assert col.conflicts("border") == []
    assert len(col.borders) == 10
    col4 = assign_colours(geoms, n_colours=4, near_mm=0)
    assert col4.conflicts("border") == []


@pytest.mark.parametrize("name", ["natural-earth", "equal-earth"])
def test_projection_width(name):
    proj = MapProjection(name, width_mm=2500)
    minx, _, maxx, _ = proj.frame().bounds
    assert maxx - minx == pytest.approx(2500, rel=1e-6)


def test_border_neighbours_count_even_when_pieces_pulled_apart():
    original = {"AAA": box(0, 0, 10, 10), "BBB": box(10, 0, 20, 10)}
    pulled_apart = {"AAA": box(0, 0, 5, 10), "BBB": box(15, 0, 20, 10)}  # 10 mm apart
    col = assign_colours(pulled_apart, near_mm=3, original=original)
    assert ("AAA", "BBB") in col.borders
    assert col.colours["AAA"] != col.colours["BBB"]
