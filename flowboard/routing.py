"""Arrow routing: which way an arrow leaves one box and enters another.

Pure Python, no Qt, so it can be unit-tested.  Rectangles are
(x, y, w, h) tuples; the result is a list of (x, y) points.  The first point
is on the source box's edge and the last point (the arrow tip) is on the
target box's edge.

Styles
  auto      tidy right-angled elbows, picked from where the boxes sit
  hv        leave from the side, go across, then down/up into the target
  vh        leave from the top/bottom, go down/up, then across into the side
  straight  a direct line between the box centres
  around_r  out of the right side, round, and into the target's right side
  around_l  the same on the left – good for feedback loops back up a flow
"""
from __future__ import annotations

GAP = 10        # boxes closer than this are treated as overlapping
MIN_OVERLAP = 24  # shared width/height needed for a straight vertical/horizontal arrow


def _edges(r):
    x, y, w, h = r
    return x, y, x + w, y + h, x + w / 2, y + h / 2   # left, top, right, bottom, cx, cy


def route(s, t, style: str = "auto", obstacles=()) -> list[tuple[float, float]]:
    """Points for an arrow from rect s to rect t.

    For "auto", `obstacles` (other boxes' rects) are used to pick, from a few
    tidy candidate routes, the first one that doesn't run behind a box.
    """
    if style == "auto" and obstacles:
        candidates = [_auto(s, t), _vh(s, t), _hv(s, t), _z(s, t, True), _z(s, t, False)]
        candidates = [c for c in candidates if c]
        for pts in candidates:
            if not any(_hits(pts, o) for o in obstacles):
                return pts
        return candidates[0]
    if style == "straight":
        return _straight(s, t)
    if style == "hv":
        pts = _hv(s, t)
        if pts:
            return pts
    if style == "vh":
        pts = _vh(s, t)
        if pts:
            return pts
    if style in ("around_r", "around_l"):
        return _around(s, t, style == "around_r")
    return _auto(s, t)


AROUND = 40   # how far an "around" arrow swings out past the boxes


def _around(s, t, right):
    sl, st, sr, sb, scx, scy = _edges(s)
    tl, tt, tr, tb, tcx, tcy = _edges(t)
    if right:
        x = max(sr, tr) + AROUND
        return [(sr, scy), (x, scy), (x, tcy), (tr, tcy)]
    x = min(sl, tl) - AROUND
    return [(sl, scy), (x, scy), (x, tcy), (tl, tcy)]


def _auto(s, t):
    sl, st, sr, sb, scx, scy = _edges(s)
    tl, tt, tr, tb, tcx, tcy = _edges(t)

    below = tt >= sb + GAP
    above = tb <= st - GAP
    if below or above:
        y0, y1 = (sb, tt) if below else (st, tb)
        lo, hi = max(sl, tl), min(sr, tr)
        if hi - lo >= MIN_OVERLAP:
            # Boxes share a column: straight vertical arrow through the overlap.
            x = scx if abs(scx - tcx) < 1 else (lo + hi) / 2
            return [(x, y0), (x, y1)]
        if tcx > sr + GAP or tcx < sl - GAP:
            # Target is off to the side: leave from the side, then turn.
            return _hv(s, t)
        mid = (y0 + y1) / 2
        return [(scx, y0), (scx, mid), (tcx, mid), (tcx, y1)]

    right = tl >= sr + GAP
    left = tr <= sl - GAP
    if right or left:
        x0, x1 = (sr, tl) if right else (sl, tr)
        lo, hi = max(st, tt), min(sb, tb)
        if hi - lo >= MIN_OVERLAP:
            y = scy if abs(scy - tcy) < 1 else (lo + hi) / 2
            return [(x0, y), (x1, y)]
        mid = (x0 + x1) / 2
        return [(x0, scy), (mid, scy), (mid, tcy), (x1, tcy)]

    return _straight(s, t)   # boxes overlap each other


def _z(s, t, vertical):
    """Three-segment Z route through the gap between the boxes."""
    sl, st, sr, sb, scx, scy = _edges(s)
    tl, tt, tr, tb, tcx, tcy = _edges(t)
    if vertical:
        if tt >= sb + GAP:
            y0, y1 = sb, tt
        elif tb <= st - GAP:
            y0, y1 = st, tb
        else:
            return None
        mid = (y0 + y1) / 2
        return [(scx, y0), (scx, mid), (tcx, mid), (tcx, y1)]
    if tl >= sr + GAP:
        x0, x1 = sr, tl
    elif tr <= sl - GAP:
        x0, x1 = sl, tr
    else:
        return None
    mid = (x0 + x1) / 2
    return [(x0, scy), (mid, scy), (mid, tcy), (x1, tcy)]


def _hits(points, rect, pad=4):
    """Does the polyline pass through rect (shrunk slightly)?"""
    x, y, w, h = rect
    l, t, r, b = x + pad, y + pad, x + w - pad, y + h - pad
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        # Liang-Barsky clip test
        dx, dy = x1 - x0, y1 - y0
        u0, u1 = 0.0, 1.0
        ok = True
        for pp, q in ((-dx, x0 - l), (dx, r - x0), (-dy, y0 - t), (dy, b - y0)):
            if pp == 0:
                if q < 0:
                    ok = False
                    break
            else:
                u = q / pp
                if pp < 0:
                    u0 = max(u0, u)
                else:
                    u1 = min(u1, u)
                if u0 > u1:
                    ok = False
                    break
        if ok:
            return True
    return False


def _hv(s, t):
    """Leave the source's side, run across to above/below the target centre,
    then turn into the target's top or bottom."""
    sl, st, sr, sb, scx, scy = _edges(s)
    tl, tt, tr, tb, tcx, tcy = _edges(t)
    if sl - GAP <= tcx <= sr + GAP:
        return None            # target directly above/below: no elbow possible
    if tt >= scy + GAP:
        y1 = tt
    elif tb <= scy - GAP:
        y1 = tb
    else:
        return None
    x0 = sr if tcx > scx else sl
    return [(x0, scy), (tcx, scy), (tcx, y1)]


def _vh(s, t):
    """Leave the source's top or bottom, run down/up level with the target
    centre, then turn into the target's side."""
    sl, st, sr, sb, scx, scy = _edges(s)
    tl, tt, tr, tb, tcx, tcy = _edges(t)
    if st - GAP <= tcy <= sb + GAP:
        return None
    if tl >= scx + GAP:
        x1 = tl
    elif tr <= scx - GAP:
        x1 = tr
    else:
        return None
    y0 = sb if tcy > scy else st
    return [(scx, y0), (scx, tcy), (x1, tcy)]


def _clip(r, fx, fy, tx, ty):
    """Point where the line from the centre of r towards (tx, ty) leaves r."""
    x, y, w, h = r
    dx, dy = tx - fx, ty - fy
    if dx == 0 and dy == 0:
        return fx, fy
    scales = []
    if dx:
        scales.append((w / 2) / abs(dx))
    if dy:
        scales.append((h / 2) / abs(dy))
    k = min(scales)
    return fx + dx * k, fy + dy * k


def _straight(s, t):
    *_, scx, scy = _edges(s)
    *_, tcx, tcy = _edges(t)
    return [_clip(s, scx, scy, tcx, tcy), _clip(t, tcx, tcy, scx, scy)]


def rounded_segments(points, radius=12.0):
    """Turn a polyline into drawing commands with rounded corners.

    Returns a list of ("M", p), ("L", p), ("Q", ctrl, p) commands, which the
    canvas turns into a QPainterPath and the tests can inspect.
    """
    if len(points) < 2:
        return []
    cmds = [("M", points[0])]
    for i in range(1, len(points) - 1):
        (x0, y0), (x1, y1), (x2, y2) = points[i - 1], points[i], points[i + 1]
        d0 = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        d1 = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        r = min(radius, d0 / 2, d1 / 2)
        if r < 0.5:
            cmds.append(("L", (x1, y1)))
            continue
        a = (x1 - (x1 - x0) / d0 * r, y1 - (y1 - y0) / d0 * r)
        b = (x1 + (x2 - x1) / d1 * r, y1 + (y2 - y1) / d1 * r)
        cmds.append(("L", a))
        cmds.append(("Q", (x1, y1), b))
    cmds.append(("L", points[-1]))
    return cmds


# --------------------------------------------------------------------------
# Manual routes ("PCB traces"): the user drags segments and bends.
#
# A manual arrow stores only its bend points (waypoints).  Where it leaves
# and enters the boxes is worked out from the nearest bend, so the arrow
# stays attached when boxes move:
#   bend above/below the box and within its width  -> leaves the top/bottom
#   bend beside the box and within its height      -> leaves the side
#   otherwise                                      -> leaves towards the bend
# --------------------------------------------------------------------------

def port(r, q):
    """Point on the edge of rect r where a line heading to q should start."""
    x, y, w, h = r
    l, t, rt, b = x, y, x + w, y + h
    qx, qy = q
    inside_x, inside_y = l <= qx <= rt, t <= qy <= b
    if inside_x and inside_y:                       # bend on/inside the box edge
        dl, dr, dt, db = qx - l, rt - qx, qy - t, b - qy
        m = min(dl, dr, dt, db)
        return (l, qy) if m == dl else (rt, qy) if m == dr else (qx, t) if m == dt else (qx, b)
    if inside_x:
        return (qx, t if qy < t else b)
    if inside_y:
        return (l if qx < l else rt, qy)
    return _clip(r, x + w / 2, y + h / 2, qx, qy)


def manual_route(s, t, waypoints) -> list[tuple[float, float]]:
    """Full point list for a manual arrow: port, bends..., port."""
    wps = [tuple(p) for p in waypoints]
    if not wps:
        return _straight(s, t)
    return [port(s, wps[0])] + wps + [port(t, wps[-1])]


def _same(a, b, tol=0.5):
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def _collinear(a, b, c, tol=0.5):
    return (abs(a[0] - b[0]) <= tol and abs(b[0] - c[0]) <= tol) or \
           (abs(a[1] - b[1]) <= tol and abs(b[1] - c[1]) <= tol)


def tidy(s, t, waypoints) -> list[tuple[float, float]]:
    """Drop bends that don't change the drawn arrow (duplicates and points in
    the middle of a straight run)."""
    wps = [tuple(p) for p in waypoints]
    changed = True
    while changed and wps:
        changed = False
        before = manual_route(s, t, wps)
        for k in range(len(wps)):
            full = manual_route(s, t, wps)
            a, b, c = full[k], full[k + 1], full[k + 2]
            if _same(a, b) or _same(b, c) or _collinear(a, b, c):
                trial = wps[:k] + wps[k + 1:]
                after = manual_route(s, t, trial)
                # keep the removal only if the arrow still covers the same ends
                if _same(after[0], before[0], 1) and _same(after[-1], before[-1], 1):
                    wps = trial
                    changed = True
                    break
    return wps


def drag_segment(points, i, dx, dy):
    """Move segment i of a full point list sideways, like dragging a PCB
    trace.  Horizontal segments move up/down, vertical ones left/right,
    diagonal ones move freely.  The neighbouring segments stretch to stay
    connected.  Returns the new waypoints (ends are recomputed from them)."""
    pts = [tuple(p) for p in points]
    a, b = pts[i], pts[i + 1]
    if abs(a[1] - b[1]) < 0.5:          # horizontal
        dx = 0
    elif abs(a[0] - b[0]) < 0.5:        # vertical
        dy = 0
    last = len(pts) - 1
    out = []
    for k, p in enumerate(pts):
        if k in (i, i + 1):
            moved = (p[0] + dx, p[1] + dy)
            if k == 0:        # was the start port: keep a bend where it was dragged to
                out.append(moved)
            elif k == last:
                out.append(moved)
            else:
                out.append(moved)
        elif 0 < k < last:
            out.append(p)
    return out


def nearest_segment(points, q, tol=8.0):
    """Index of the segment of `points` within tol of q, or None."""
    best = None
    qx, qy = q
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:])):
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((qx - x0) * dx + (qy - y0) * dy) / L2))
        d = ((x0 + u * dx - qx) ** 2 + (y0 + u * dy - qy) ** 2) ** 0.5
        if d <= tol and (best is None or d < best[0]):
            best = (d, i)
    return best[1] if best else None


# --------------------------------------------------------------------------
# Crossings: where two arrows cross, one gets a small gap so it's clear they
# pass over each other rather than join.
# --------------------------------------------------------------------------

def crossing(a0, a1, b0, b1, end_tol=4.0):
    """Point where segment a crosses segment b, or None.

    Only true crossings count: touching at an end, a bend or running along
    the same line (arrows sharing a trunk) is not a crossing."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a0, a1, b0, b1
    d = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3)
    if abs(d) < 1e-9:
        return None                          # parallel or collinear
    u = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / d
    v = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / d
    la = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    lb = ((x4 - x3) ** 2 + (y4 - y3) ** 2) ** 0.5
    if la == 0 or lb == 0:
        return None
    ta, tb = end_tol / la, end_tol / lb
    if ta < u < 1 - ta and tb < v < 1 - tb:
        return (x1 + u * (x2 - x1), y1 + u * (y2 - y1))
    return None


def is_horizontal(a, b):
    return abs(a[1] - b[1]) < 0.5 and abs(a[0] - b[0]) >= 0.5


def crossings(paths: dict, order: dict | None = None) -> dict:
    """{edge_id: [points]} -> {edge_id: [(x, y) where this arrow gets a gap]}.

    `order` ({edge_id: z}) is the stacking order: where two arrows cross, the
    one further back gets the gap.  Between arrows on the same level the
    horizontal run gets the gap (the vertical stays solid, as on a circuit
    diagram); for other angles the older arrow (lower id) gets it."""
    order = order or {}
    gaps: dict = {k: [] for k in paths}
    boxes = {}
    for k, pts in paths.items():
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        boxes[k] = (min(xs), min(ys), max(xs), max(ys))
    keys = sorted(paths)
    for i, a in enumerate(keys):
        ax0, ay0, ax1, ay1 = boxes[a]
        for b in keys[i + 1:]:
            bx0, by0, bx1, by1 = boxes[b]
            if bx0 > ax1 or bx1 < ax0 or by0 > ay1 or by1 < ay0:
                continue
            pa, pb = paths[a], paths[b]
            for sa in zip(pa, pa[1:]):
                for sb in zip(pb, pb[1:]):
                    q = crossing(sa[0], sa[1], sb[0], sb[1])
                    if q is None:
                        continue
                    za, zb = order.get(a, 0), order.get(b, 0)
                    if za != zb:
                        under = a if za < zb else b
                    else:
                        ha, hb = is_horizontal(*sa), is_horizontal(*sb)
                        under = a if (ha and not hb) else b if (hb and not ha) else a
                    gaps[under].append(q)
    return gaps


def touches_box(points, rect, margin=3.0) -> bool:
    """Does the line run through, or right along, rect (grown by margin)?"""
    x, y, w, h = rect
    return _hits(points, (x - margin, y - margin, w + 2 * margin, h + 2 * margin), pad=0)
