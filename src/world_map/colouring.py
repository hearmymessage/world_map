"""Assign a small palette of colours so neighbouring countries contrast.

Two kinds of adjacency are considered:

* **border** – the countries share a land border (or their pieces touch).
  These must differ; 5 colours is always enough for a planar map, and is
  plenty even with exclaves.
* **near** – the countries are within ``near_mm`` of each other on the map,
  e.g. across a narrow strait (UK/France). These *should* differ, but are a
  lower priority.

The colouring starts from a DSatur greedy colouring and is improved by a
seeded local search that minimises weighted conflicts and then keeps colour
usage balanced.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

import shapely
from shapely.geometry.base import BaseGeometry

DEFAULT_PALETTE = [
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#009E73",  # green
    "#F0E442",  # yellow
    "#CC79A7",  # pink
]

BORDER_WEIGHT = 100
NEAR_WEIGHT = 1


@dataclass
class Colouring:
    colours: dict[str, int]  # country code -> palette index
    borders: set[tuple[str, str]] = field(default_factory=set)
    near: set[tuple[str, str]] = field(default_factory=set)

    def conflicts(self, kind: str = "border") -> list[tuple[str, str]]:
        edges = self.borders if kind == "border" else self.near
        return sorted((a, b) for a, b in edges if self.colours[a] == self.colours[b])

    def neighbours(self, code: str) -> list[str]:
        out = {b for a, b in self.borders | self.near if a == code}
        out |= {a for a, b in self.borders | self.near if b == code}
        return sorted(out)

    def usage(self, n: int) -> list[int]:
        counts = [0] * n
        for c in self.colours.values():
            counts[c] += 1
        return counts


def adjacency(
    geoms: dict[str, BaseGeometry],
    near_mm: float,
    touch_mm: float = 0.05,
    original: dict[str, BaseGeometry] | None = None,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Return (border, near) edge sets as sorted code pairs."""
    codes = [c for c in geoms if not geoms[c].is_empty]
    gs = [geoms[c] for c in codes]
    tree = shapely.STRtree(gs)
    borders: set[tuple[str, str]] = set()
    near: set[tuple[str, str]] = set()

    a_idx, b_idx = tree.query(gs, predicate="dwithin", distance=max(near_mm, touch_mm))
    for a, b in zip(a_idx.tolist(), b_idx.tolist()):
        if a >= b:
            continue
        pair = tuple(sorted((codes[a], codes[b])))
        touching = gs[a].distance(gs[b]) <= touch_mm
        if not touching and original is not None:
            oa, ob = original.get(pair[0]), original.get(pair[1])
            touching = oa is not None and ob is not None and oa.distance(ob) <= touch_mm
        (borders if touching else near).add(pair)

    # Countries that share a border in the source data are neighbours even if
    # smoothing has pulled their pieces apart (e.g. Switzerland and Austria).
    if original is not None:
        ocodes = [c for c in codes if c in original and not original[c].is_empty]
        ogs = [original[c] for c in ocodes]
        a_idx, b_idx = shapely.STRtree(ogs).query(ogs, predicate="dwithin", distance=touch_mm)
        for a, b in zip(a_idx.tolist(), b_idx.tolist()):
            if a < b:
                pair = tuple(sorted((ocodes[a], ocodes[b])))
                near.discard(pair)
                borders.add(pair)
    return borders, near


def _dsatur(nodes: list[str], adj: dict[str, dict[str, int]], k: int) -> dict[str, int]:
    colours: dict[str, int] = {}
    order = sorted(nodes, key=lambda n: -len(adj[n]))
    uncoloured = set(nodes)
    while uncoloured:
        def key(n):
            sat = {colours[m] for m in adj[n] if m in colours}
            return (len(sat), len(adj[n]), -order.index(n))

        node = max(uncoloured, key=key)
        cost = [0] * k
        for m, w in adj[node].items():
            if m in colours:
                cost[colours[m]] += w
        colours[node] = min(range(k), key=lambda c: (cost[c], c))
        uncoloured.remove(node)
    return colours


def assign_colours(
    geoms: dict[str, BaseGeometry],
    n_colours: int = 5,
    near_mm: float = 3.0,
    original: dict[str, BaseGeometry] | None = None,
    seed: int = 1,
    iterations: int = 200,
    prefer: dict[str, int] | None = None,
) -> Colouring:
    """Colour each non-empty geometry with one of ``n_colours`` palette indices.

    ``prefer`` gives colours to keep where possible (e.g. from a run with a
    different cutter), so switching between variants doesn't reshuffle them.
    Priorities: no border clashes, then no near clashes, then keep preferred
    colours, then balance colour usage.
    """
    if n_colours < 2:
        raise ValueError("need at least 2 colours")
    borders, near = adjacency(geoms, near_mm, original=original)
    nodes = sorted(c for c in geoms if not geoms[c].is_empty)
    adj: dict[str, dict[str, int]] = {n: {} for n in nodes}
    for a, b in near:
        adj[a][b] = adj[b][a] = NEAR_WEIGHT
    for a, b in borders:
        adj[a][b] = adj[b][a] = BORDER_WEIGHT
    prefer = {n: c for n, c in (prefer or {}).items() if n in adj and 0 <= c < n_colours}

    def changed_from_prefer(n: str, c: int) -> int:
        return int(n in prefer and prefer[n] != c)

    def cost(col: dict[str, int]) -> tuple[int, int, int]:
        conflict = sum(w for a in nodes for b, w in adj[a].items() if a < b and col[a] == col[b])
        changes = sum(changed_from_prefer(n, c) for n, c in col.items())
        usage = [0] * n_colours
        for c in col.values():
            usage[c] += 1
        return conflict, changes, max(usage) - min(usage)

    rng = random.Random(seed)
    colours = _dsatur(nodes, adj, n_colours)
    colours.update(prefer)
    best, best_cost = dict(colours), cost(colours)

    for _ in range(iterations):
        usage = [0] * n_colours
        for c in colours.values():
            usage[c] += 1
        order = nodes[:]
        rng.shuffle(order)
        changed = False
        for n in order:
            pen = [0] * n_colours
            for m, w in adj[n].items():
                pen[colours[m]] += w
            current = colours[n]
            choice = min(
                range(n_colours),
                key=lambda c: (
                    pen[c],
                    changed_from_prefer(n, c),
                    usage[c] - (1 if c == current else 0),
                    rng.random(),
                ),
            )
            if choice != current:
                usage[current] -= 1
                usage[choice] += 1
                colours[n] = choice
                changed = True
        c = cost(colours)
        if c < best_cost:
            best, best_cost = dict(colours), c
        if best_cost[0] == 0 and (prefer or best_cost[2] <= 1):
            break
        if not changed:
            # Perturb to escape a local optimum.
            for n in rng.sample(nodes, k=max(1, len(nodes) // 20)):
                colours[n] = rng.randrange(n_colours)

    return Colouring(colours=best, borders=borders, near=near)
