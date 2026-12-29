"""Copy, cut and paste flowchart items.

Copying puts the selection on the system clipboard in three forms:
  * Flowboard items (JSON), so Ctrl+V pastes them as editable boxes, notes,
    boundaries and arrows, in this board or any other Flowboard window;
  * a large, sharp PNG picture (3x screen size), for Word, PowerPoint,
    Outlook, Teams and so on;
  * an SVG vector image, for apps that take one (Inkscape, newer Office).
The pictures look the way the items look on the board, without the
selection outlines.
"""
from __future__ import annotations

import json
import math
from datetime import date

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QPointF, QRect, QRectF, QSize
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgGenerator

from . import export

MIME = "application/x-flowboard-items"
IMAGE_SCALE = 3          # picture size compared with the board at 100% zoom
MAX_SIDE = 12000         # keep the picture within what other apps will take

NODE_FIELDS = ("kind", "x", "y", "w", "h", "text", "color", "font_size", "z", "in_gantt", "start",
               "duration", "progress", "deadline", "show_dates", "line", "outline", "align",
               "status", "done_on", "priority", "labels", "checklist", "notes")
EDGE_FIELDS = ("label", "color", "style", "dependency", "link", "lag", "line", "points", "z")


def _plain(v):
    return v.isoformat() if isinstance(v, date) else v


def chosen_items(scene):
    """The selection, plus whatever is inside selected boundaries, and the
    arrows running between the chosen boxes."""
    nodes = set(scene.selected_node_ids())
    for i in list(nodes):
        nodes |= set(scene.frame_contents(i))
    edges = {e.id for e in scene.project.edges.values()
             if e.src in nodes and e.dst in nodes}
    return nodes, edges


def items_to_json(project, nodes, edges) -> dict:
    out_nodes = []
    for i in sorted(nodes, key=lambda i: project.nodes[i].z):
        n = project.nodes[i]
        d = {k: _plain(getattr(n, k)) for k in NODE_FIELDS}
        d["id"] = i
        d["people"] = [{"name": project.people[p].name, "color": project.people[p].color}
                       for p in n.people if p in project.people]
        sec = project.sections.get(n.section) if n.section is not None else None
        d["section"] = sec.name if sec else None
        d["label_colors"] = {name: project.label_color(name) for name in n.labels}
        out_nodes.append(d)
    out_edges = []
    for i in sorted(edges, key=lambda i: project.edges[i].z):
        e = project.edges[i]
        d = {k: getattr(e, k) for k in EDGE_FIELDS}
        d["src"], d["dst"] = e.src, e.dst
        out_edges.append(d)
    return {"flowboard": 1, "nodes": out_nodes, "edges": out_edges}


def _render(scene, nodes, edges):
    """(png bytes, svg bytes) of the items, as they look on the board."""
    src = export.flow_source(scene, (nodes, edges))
    r = src.rect
    k = min(IMAGE_SCALE, MAX_SIDE / max(r.width(), r.height(), 1))
    img = QImage(max(1, math.ceil(r.width() * k)), max(1, math.ceil(r.height() * k)),
                 QImage.Format_ARGB32)
    img.setDotsPerMeterX(round(96 * k / 0.0254))   # pastes at the board's real size, just sharper
    img.setDotsPerMeterY(round(96 * k / 0.0254))
    img.fill(QColor("white"))

    svg_buf = QBuffer()
    svg_buf.open(QIODevice.WriteOnly)
    gen = QSvgGenerator()
    gen.setOutputDevice(svg_buf)
    gen.setResolution(96)
    w, h = math.ceil(r.width()), math.ceil(r.height())
    gen.setSize(QSize(w, h))
    gen.setViewBox(QRect(0, 0, w, h))

    with src.prepare():
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        src.draw(p, QRectF(0, 0, img.width(), img.height()), r)
        p.end()
        p = QPainter(gen)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.fillRect(QRectF(0, 0, w, h), QColor("white"))
        src.draw(p, QRectF(0, 0, r.width(), r.height()), r)
        p.end()
    svg_buf.close()

    png = QBuffer()
    png.open(QIODevice.WriteOnly)
    img.save(png, "PNG")
    return img, bytes(png.data()), bytes(svg_buf.data())


def copy_selection(scene) -> int:
    """Put the selected items on the clipboard.  Returns how many boxes etc."""
    nodes, edges = chosen_items(scene)
    if not nodes:
        return 0
    data = QMimeData()
    data.setData(MIME, QByteArray(json.dumps(items_to_json(scene.project, nodes, edges)).encode()))
    img, png, svg = _render(scene, nodes, edges)
    data.setImageData(img)
    data.setData("image/png", QByteArray(png))
    data.setData("image/svg+xml", QByteArray(svg))
    QGuiApplication.clipboard().setMimeData(data)
    return len(nodes)


def can_paste() -> bool:
    data = QGuiApplication.clipboard().mimeData()
    return bool(data and data.hasFormat(MIME))


def paste(scene, at: QPointF | None = None, offset: float = 30) -> list[int]:
    """Add the clipboard's items to the board and select them.  at: where
    the top-left of the group goes (e.g. the mouse); otherwise they land
    `offset` down and right of where they were copied from."""
    data = QGuiApplication.clipboard().mimeData()
    if not data or not data.hasFormat(MIME):
        return []
    try:
        payload = json.loads(bytes(data.data(MIME)).decode())
    except ValueError:
        return []
    return add_items(scene, payload, at, offset)


def add_items(scene, payload: dict, at: QPointF | None = None, offset: float = 30) -> list[int]:
    p = scene.project
    ns, es = payload.get("nodes", []), payload.get("edges", [])
    if not ns:
        return []
    if at is not None:
        dx = at.x() - min(n["x"] for n in ns)
        dy = at.y() - min(n["y"] for n in ns)
    else:
        dx = dy = offset
    people = {pp.name: pp.id for pp in p.people.values()}
    sections = {s.name: s.id for s in p.sections.values()}
    mapping: dict[int, int] = {}
    with p.batch():
        for n in ns:
            vals = {k: n[k] for k in NODE_FIELDS if k in n and k not in ("kind", "x", "y", "z")}
            for k in ("start", "deadline", "done_on"):
                if k in vals:
                    vals[k] = date.fromisoformat(vals[k]) if vals.get(k) else None
            for name, color in n.get("label_colors", {}).items():   # labels from another board
                p.add_label(name, color)
            pids = []
            for person in n.get("people", []):
                if person["name"] not in people:           # pasted from another board
                    people[person["name"]] = p.add_person(person["name"], person["color"]).id
                pids.append(people[person["name"]])
            vals["people"] = pids
            vals["section"] = sections.get(n.get("section"))
            node = p.add_node(n.get("kind", "box"), n["x"] + dx, n["y"] + dy, **vals)
            mapping[n["id"]] = node.id
        for e in es:
            if e["src"] in mapping and e["dst"] in mapping:
                vals = {k: e[k] for k in EDGE_FIELDS if k in e and k != "z"}
                vals["points"] = [[x + dx, y + dy] for x, y in vals.get("points", [])]
                p.add_edge(mapping[e["src"]], mapping[e["dst"]], **vals)
    new = list(mapping.values())
    scene.select_ids(new, [i for i, ed in p.edges.items() if ed.src in mapping.values()
                           and ed.dst in mapping.values()])
    return new
