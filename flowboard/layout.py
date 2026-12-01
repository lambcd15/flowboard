"""Automatic flowchart layout for tasks created on the Gantt page.

Pure Python (no Qt) so it can be tested.  A simple layered layout:

1. Each task's layer is the length of its longest chain of predecessors,
   so tasks flow top-to-bottom in dependency order.
2. Within a layer, tasks keep Gantt order (sections, then rows), then are
   nudged to sit under the average position of their predecessors, which
   cuts down on crossing arrows.
3. Layers are centred on each other and placed below anything already on
   the board.
"""
from __future__ import annotations

from . import schedule

BOX_W, BOX_H = 200, 100
GAP_X, GAP_Y = 60, 80


def layered_layout(ids: list[int], deps: list[tuple[int, int]], order_key,
                   origin: tuple[float, float] = (0, 0),
                   size: tuple[float, float] = (BOX_W, BOX_H)) -> dict[int, tuple[float, float]]:
    """Return {id: (x, y)} top-left positions for the boxes."""
    if not ids:
        return {}
    idset = set(ids)
    deps = [(a, b) for a, b in deps if a in idset and b in idset and a != b]
    order, ignored = schedule.topo_order(ids, deps, order_key)
    ignored = set(ignored)
    preds: dict[int, list[int]] = {i: [] for i in ids}
    for a, b in deps:
        if (a, b) not in ignored:
            preds[b].append(a)

    layer: dict[int, int] = {}
    for i in order:
        layer[i] = max((layer[p] + 1 for p in preds[i]), default=0)

    layers: dict[int, list[int]] = {}
    for i in sorted(ids, key=order_key):
        layers.setdefault(layer[i], []).append(i)

    w, h = size
    pitch = w + GAP_X
    slot: dict[int, float] = {}
    for depth in sorted(layers):
        row = layers[depth]
        if depth:
            base = {i: k for k, i in enumerate(row)}

            def bary(i):
                ps = [slot[p] for p in preds[i] if p in slot]
                return sum(ps) / len(ps) if ps else base[i]
            row.sort(key=lambda i: (bary(i), base[i]))
        for k, i in enumerate(row):
            slot[i] = k - (len(row) - 1) / 2       # centred around 0

    widest = max(len(r) for r in layers.values())
    ox, oy = origin
    cx = ox + (widest - 1) / 2 * pitch
    return {i: (round(cx + slot[i] * pitch), round(oy + layer[i] * (h + GAP_Y))) for i in ids}
