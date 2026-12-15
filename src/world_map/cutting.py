"""Turn projected country outlines into outlines a round CNC cutter can cut.

A cutter of radius r cutting the *outside* of a piece cannot make an inside
(concave) corner sharper than radius r, and cannot get into a notch narrower
than 2r. The shape it actually produces is the morphological *closing* of the
piece: ``piece.buffer(r).buffer(-r)``.

Countries are not cut in isolation, though: neighbouring pieces must fit
together. If piece A's inside corner is rounded, neighbour B's matching
outside corner must be rounded the same way or they overlap. So every land
border must be smooth to radius r on *both* sides, and both sides must use
the *same* curve or there are gaps. Coastlines are different: only one piece
is cut there, so convex detail (peninsulas, islands) is kept.

Countries are processed one at a time, smallest first, so small countries
keep as much of their shape as possible and larger neighbours take the
complement:

1. *open* (``buffer(-r).buffer(r)``) the country against the countries not
   yet processed, treating sea and unclaimed land as free space: convex
   corners along land borders are rounded and slivers narrower than the
   cutter are given up;
2. *close* each resulting polygon (each is a separate physical piece) so
   its inside corners can be cut, without entering finished pieces; drop
   pieces smaller than ``min_area_mm2``;
3. land given up becomes claimable by later neighbours, so the next
   country's border follows this one's smoothed border exactly.

Then globally:

4. where a piece still has an inside corner the cutter can't reach
   (typically where a land border meets the coast), it gets the rounded fill
   the cutter would leave anyway and the neighbour is shaved to match (a
   convex arc for the neighbour, which is always cuttable);
5. every final piece is checked for remaining uncuttable area ("defect").

Slivers narrower than the cutter at three-country junctions, and countries
too small or narrow for the cutter, remain as gaps; they are reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import shapely
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry

EMPTY = MultiPolygon()


@dataclass
class CutSettings:
    tool_diameter: float = 6.35  # mm
    min_area_mm2: float = 8.0  # smaller pieces are dropped (~3.2 mm diameter dot)
    quad_segs: int = 16  # segments per quarter circle on rounded corners
    output_tolerance: float = 0.01  # mm, final vertex clean-up
    defect_tolerance: float = 0.01  # mm², uncuttable area ignored as numerical noise

    @property
    def radius(self) -> float:
        return self.tool_diameter / 2

    @property
    def min_area(self) -> float:
        return self.min_area_mm2


@dataclass
class CutResult:
    code: str
    original: BaseGeometry  # projected outline, mm
    cut: BaseGeometry = EMPTY  # outline to cut, mm
    dropped_parts: int = 0  # pieces dropped as too small
    dropped_area: float = 0.0
    defect_area: float = 0.0  # remaining area the cutter cannot reproduce
    notes: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.cut.is_empty:
            return "omitted"
        if self.dropped_parts:
            return "reduced"
        return "ok"

    @property
    def added(self) -> BaseGeometry:
        """Area in the cut outline that is not in the original."""
        return self.cut.difference(self.original)

    @property
    def removed(self) -> BaseGeometry:
        """Area in the original that is not in the cut outline."""
        return self.original.difference(self.cut)

    @property
    def parts(self) -> list[Polygon]:
        return polygons(self.cut)

    def focus_bounds(self) -> tuple[float, float, float, float]:
        """Bounds of the main landmass (largest original polygon), so that e.g.
        France is not shown at the scale of all its overseas territories."""
        parts = polygons(self.original) or polygons(self.cut)
        main = max(parts, key=lambda p: p.area)
        return main.bounds


def polygons(geom: BaseGeometry) -> list[Polygon]:
    """All non-empty polygons in a geometry."""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in polygons(g)]
    return []


def as_multipolygon(geoms) -> MultiPolygon:
    parts = [p for g in geoms for p in polygons(g)]
    return MultiPolygon(parts) if parts else EMPTY


def closing(geom: BaseGeometry, r: float, quad_segs: int = 16) -> BaseGeometry:
    """Fill concave corners/notches the cutter can't reach (round inside corners)."""
    return geom.buffer(r, quad_segs=quad_segs).buffer(-r, quad_segs=quad_segs)


def opening(geom: BaseGeometry, r: float, quad_segs: int = 16) -> BaseGeometry:
    """Round convex corners and remove features narrower than 2r."""
    return geom.buffer(-r, quad_segs=quad_segs).buffer(r, quad_segs=quad_segs)


def defect(geom: BaseGeometry, r: float, quad_segs: int = 16, noise: float = 0.02) -> BaseGeometry:
    """Area the cutter would leave behind (should be empty for a cuttable piece).

    Each polygon is a separate physical piece, so it is checked on its own.
    Tiny slivers caused by polygonal approximation of arcs are ignored.
    """
    found = []
    for part in polygons(geom):
        d = closing(part, r, quad_segs).difference(part)
        found.extend(polygons(d.buffer(-noise).buffer(noise)))
    return as_multipolygon(found)


def close_pieces(geom: BaseGeometry, r: float, quad_segs: int = 16) -> list[Polygon]:
    """Close each polygon separately (each is its own physical piece).

    If two closed pieces overlap they become one piece, and the join can
    create new tight inside corners, so repeat until nothing merges.
    """
    parts = polygons(geom)
    while True:
        closed = [closing(p, r, quad_segs) for p in parts]
        merged = polygons(shapely.union_all(closed)) if closed else []
        if len(merged) == len(closed):
            return merged
        parts = merged


def fill_gaps(results: dict[str, CutResult], settings: CutSettings, min_gap: float = 0.5) -> None:
    """Merge uncovered land into the adjacent piece with the longest shared edge."""
    live = [r for r in results.values() if not r.cut.is_empty]
    if not live:
        return
    land = shapely.union_all([r.original for r in results.values()])
    uncovered = land.difference(shapely.union_all([r.cut for r in live]))
    touch = 0.01
    for gap in polygons(uncovered):
        if gap.area < min_gap:
            continue
        edge = gap.exterior
        best, best_len = None, 0.0
        for r in live:
            if r.cut.distance(gap) > touch:
                continue
            shared = edge.intersection(r.cut.buffer(touch)).length
            if shared > best_len:
                best, best_len = r, shared
        # Only fill gaps that are mostly enclosed by pieces, i.e. inland holes,
        # not land that was dropped because it is a tiny island or coastal sliver.
        if best is None or best_len < 0.2 * edge.length:
            continue
        best.cut = as_multipolygon(polygons(shapely.make_valid(shapely.union_all([best.cut, gap]))))


def make_cuttable(
    originals: dict[str, BaseGeometry],
    settings: CutSettings | None = None,
    only: set[str] | None = None,
) -> dict[str, CutResult]:
    """Compute cut outlines for every country.

    ``only`` limits the work to those countries plus their neighbours (enough
    to inspect a single country quickly); the neighbours are returned too,
    but may differ slightly from a full run.
    """
    settings = settings or CutSettings()
    r, qs = settings.radius, settings.quad_segs

    codes = list(originals)
    geoms = [originals[c] for c in codes]
    tree = shapely.STRtree(geoms)

    def near(i: int, dist: float) -> list[int]:
        found = tree.query(geoms[i], predicate="dwithin", distance=dist)
        return [int(j) for j in found if j != i]

    work = set(range(len(codes)))
    if only:
        targets = {codes.index(c) for c in only if c in originals}
        work = set(targets)
        for i in targets:
            work.update(near(i, 4 * r))

    results: dict[str, CutResult] = {}
    processed: set[int] = set()
    assigned: list[BaseGeometry] = []  # finished pieces (per country)
    leftover: list[Polygon] = []  # land given up by finished countries

    # Smallest first: small countries keep as much of their shape as possible
    # and their larger neighbours take the complement.
    for i in sorted(work, key=lambda k: (geoms[k].area, codes[k])):
        P = geoms[i]
        res = CutResult(code=codes[i], original=P)
        results[codes[i]] = res

        minx, miny, maxx, maxy = P.bounds
        pad = 4 * r
        window = box(minx - pad, miny - pad, maxx + pad, maxy + pad)
        unprocessed = [geoms[j].intersection(window) for j in near(i, pad) if j not in processed]
        taken = shapely.union_all([a.intersection(window) for a in assigned if a.intersects(window)])
        near_left = [p for p in leftover if p.intersects(window)]
        leftover = [p for p in leftover if not p.intersects(window)]

        # 1. Open: round convex corners / remove slivers along land borders.
        #    Sea and land nobody has claimed count as free space.
        obstacles = shapely.union_all([*unprocessed, taken])
        free = window.difference(obstacles)
        region = shapely.union_all([P, *near_left]).difference(taken)
        opened = opening(free, r, qs).intersection(region)
        opened = as_multipolygon(p for p in polygons(opened) if p.intersection(P).area > 1e-9)
        if opened.is_empty:
            res.notes.append("narrower than the cutter everywhere along its land borders")

        # 2. Close each piece (rounds inside corners), never into finished pieces.
        kept = []
        for part in close_pieces(opened, r, qs):
            part = part.difference(taken) if not taken.is_empty else part
            for piece in polygons(shapely.make_valid(part)):
                piece = piece.simplify(settings.output_tolerance, preserve_topology=True)
                if piece.area < settings.min_area:
                    if piece.area > 1e-3:
                        res.dropped_parts += 1
                        res.dropped_area += piece.area
                else:
                    kept.append(piece)
        res.cut = as_multipolygon(kept)
        assigned.append(res.cut)
        processed.add(i)

        # 3. Land this country gave up is free for later neighbours to claim.
        given_up = shapely.union_all([P, *near_left]).difference(res.cut)
        if not taken.is_empty:
            given_up = given_up.difference(taken)
        leftover.extend(p for p in polygons(given_up) if p.area > 1e-4)

    # 3b. Land nobody could keep (e.g. a spike of a large country narrower than
    #     the cutter) would leave a hole in the map: give each such gap to the
    #     neighbouring piece sharing most of its edge. Step 4 then rounds the
    #     joins and trims the other neighbours to match.
    fill_gaps(results, settings)

    # 4. Where a piece still has an inside corner the cutter can't reach
    #    (typically where a land border meets the coast), give it the rounded
    #    fill the cutter would leave anyway and shave that off the neighbour.
    #    Seen from the neighbour the shaved edge is a convex arc, which is
    #    always cuttable.
    for _ in range(5):
        changed = False
        for res in results.values():
            d = defect(res.cut, r, qs)
            if d.area < settings.defect_tolerance:
                continue
            res.cut = as_multipolygon(close_pieces(res.cut, r, qs))
            for other in results.values():
                if other is res or other.cut.intersection(res.cut).area < 1e-9:
                    continue
                other.cut = as_multipolygon(
                    p for p in polygons(shapely.make_valid(other.cut.difference(res.cut)))
                    if p.area > 1e-3
                )
            changed = True
        if not changed:
            break

    # 5. Trimming may have shrunk pieces below the minimum; then check what
    #    the cutter can actually make.
    for res in results.values():
        kept = []
        for piece in polygons(res.cut):
            if piece.area >= settings.min_area:
                kept.append(piece)
            elif piece.area > 1e-3:
                res.dropped_parts += 1
                res.dropped_area += piece.area
        res.cut = as_multipolygon(kept)
        res.defect_area = defect(res.cut, r, qs).area
        if res.cut.is_empty and not res.notes:
            res.notes.append("all pieces smaller than the minimum piece area")

    return results
