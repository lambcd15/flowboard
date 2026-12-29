"""The flowchart page: an endless, zoomable board of boxes, notes and arrows.

Classes
  NodeItem     draws one box or sticky note (and its resize handle)
  EdgeItem     draws one arrow between two nodes
  InlineEditor the text cursor you get when you double-click a box
  FlowScene    holds the items, mirrors the Project, handles arrow drawing
  FlowView     the scrolling/zooming window onto the scene

Board units are pixels at 100% zoom.  All fonts use pixel sizes so text is
the same size on screen, in SVG and in PDF.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetricsF, QPainter,
                           QPainterPath, QPainterPathStroker, QPen, QPolygonF,
                           QTextOption)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGraphicsItem, QGraphicsLineItem,
                               QGraphicsPathItem,
                               QGraphicsScene, QGraphicsTextItem, QGraphicsView, QHBoxLayout,
                               QLabel, QMenu, QRubberBand, QToolButton)

from . import routing
from .model import (BOX_SIZES, MIN_H, MIN_W, PRIORITIES, PRIORITY_COLORS, STATUSES, TITLE_ALIGN,
                    Project)

BG = QColor("#F1F3F7")
DOT = QColor("#C3C9D4")
BORDER = QColor("#C5CDD8")
SELECT = QColor("#2563EB")
TEXT_DARK = QColor("#1F2937")
MUTED = QColor("#6B7280")
LATE = QColor("#DC2626")
# "Highlight connections" colours
HL_UP = QColor("#EA580C")       # upstream: what leads to the box
HL_DOWN = QColor("#16A34A")     # downstream: what the box leads to
HL_ORIGIN = QColor("#7C3AED")   # the box you started from
HL_IN = QColor("#0284C7")       # inside a highlighted boundary
HL_DIM = 0.22                   # how faint everything else gets


def highlight_role(h, kind: str, i):
    """Where node/arrow i sits in highlight h: 'origin', 'up', 'down',
    'both' or None.  Shared by the flowchart and the Gantt chart."""
    if not h:
        return None
    if kind == "n":
        if i == h["origin"]:
            return "origin"
        if i in h.get("inside", ()):
            return "inside"
        up, dn = i in h["up"], i in h["down"]
    else:
        if i in h.get("inside_e", ()):
            return "inside"
        up, dn = i in h["up_e"], i in h["down_e"]
    return "both" if up and dn else "up" if up else "down" if dn else None
OVERLAP_C = QColor("#7C3AED")
DONE_C = QColor("#16A34A")          # ticked-off tasks
TICK_R = 7                          # radius of the tick circle on task boxes


def draw_status(p: QPainter, c: QPointF, status: str, r: float = TICK_R, muted=QColor("#94A3B8")):
    """Planner-style progress circle: empty (not started), half (in progress),
    green with a tick (completed)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    if status == "done":
        p.setPen(Qt.NoPen)
        p.setBrush(DONE_C)
        p.drawEllipse(c, r, r)
        pen = QPen(QColor("white"), max(1.6, r / 3.5), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(QPolygonF([QPointF(c.x() - r * 0.45, c.y() + r * 0.02),
                                  QPointF(c.x() - r * 0.1, c.y() + r * 0.38),
                                  QPointF(c.x() + r * 0.5, c.y() - r * 0.35)]))
    else:
        p.setPen(QPen(muted if status == "todo" else SELECT, 1.6))
        p.setBrush(QColor("white"))
        p.drawEllipse(c, r, r)
        if status == "doing":                     # half-filled
            path = QPainterPath()
            path.moveTo(c)
            path.arcTo(QRectF(c.x() - r + 2.5, c.y() - r + 2.5, 2 * r - 5, 2 * r - 5), 90, -180)
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(SELECT)
            p.drawPath(path)
    p.restore()


def draw_priority(p: QPainter, rect: QRectF, priority: str):
    """A small badge: !! urgent, ! important, ↓ low (nothing for medium)."""
    if priority not in ("urgent", "important", "low"):
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor(PRIORITY_COLORS[priority])
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
    p.setPen(QColor("white"))
    f = px_font(max(7, rect.height() * 0.72), bold=True)
    p.setFont(f)
    p.drawText(rect, Qt.AlignCenter, {"urgent": "!!", "important": "!", "low": "↓"}[priority])
    p.restore()
GRID = 10            # snap grid
DOT_SPACING = 20     # background dots
HANDLE = 10          # resize handle size
SIDE_OFF = 18        # "+" side buttons: distance outside the box edge
SIDE_R = 8           # "+" side buttons: radius
SIDES = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}
NEAR = 160           # a box this close beside a side counts as "nearby"
GAP_V, GAP_H = 60, 80  # spacing for new boxes made from a side button
ARROW_LEN, ARROW_W = 11.0, 9.0


def px_font(pt: float, bold=False, italic=False) -> QFont:
    """A font sized in pixels (pt * 4/3), so it prints at the size you see."""
    f = QFont()
    f.setPixelSize(max(6, round(pt * 4 / 3)))
    f.setBold(bold)
    f.setItalic(italic)
    return f


def text_color_for(bg: QColor) -> QColor:
    lum = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
    return TEXT_DARK if lum > 140 else QColor("#FFFFFF")


def border_for(fill: QColor) -> QColor:
    return BORDER if fill.lightness() > 235 else fill.darker(135)


def snap(v: float, step: float = GRID) -> float:
    return round(v / step) * step


def fmt_day(d) -> str:
    return f"{d.day} {d.strftime('%b')}"


# ============================================================================
class NodeItem(QGraphicsItem):
    """A box or a sticky note.  Position = top-left corner on the board."""

    def __init__(self, flow: "FlowScene", node_id: int):
        super().__init__()
        self.flow = flow
        self.node_id = node_id
        self.w = self.h = 0.0
        self.edges: set[EdgeItem] = set()
        self.editing = False
        self._resizing = False
        self._hover = False
        self._hover_side = None
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable |
                      QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.sync()

    @property
    def node(self):
        return self.flow.project.nodes[self.node_id]

    def sync(self):
        """Copy size/position from the model."""
        n = self.node
        if (n.w, n.h) != (self.w, self.h):
            self.prepareGeometryChange()
            self.w, self.h = n.w, n.h
        self.flow._syncing = True
        self.setPos(n.x, n.y)
        self.flow._syncing = False
        self.setZValue(n.z)
        self.update()
        self.update_edges()

    def rect(self) -> QRectF:
        return QRectF(0, 0, self.w, self.h)

    def scene_rect(self) -> QRectF:
        return QRectF(self.pos().x(), self.pos().y(), self.w, self.h)

    def boundingRect(self) -> QRectF:
        m = SIDE_OFF + SIDE_R + 2
        return QRectF(-m, -m, self.w + 2 * m, self.h + 2 * m)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        if self._show_sides():
            # while hovered, a halo around the box keeps the "+" buttons
            # reachable; clicks in the halo (off a button) pass through.
            m = SIDE_OFF + SIDE_R
            p.addRect(self.rect().adjusted(-m, -m, m, m))
        else:
            p.addRect(self.rect())
        p.addRect(self._handle_rect())
        return p

    # "+" buttons on each side: click to add a linked box (or link a nearby one)
    def _show_sides(self) -> bool:
        n = self.flow.project.nodes.get(self.node_id)
        return (self._hover and n is not None and n.kind == "box" and not self.editing
                and not self.flow.connect_mode and not self.flow.exporting
                and not self._resizing)

    def _side_centres(self) -> dict:
        return {"top": QPointF(self.w / 2, -SIDE_OFF), "bottom": QPointF(self.w / 2, self.h + SIDE_OFF),
                "left": QPointF(-SIDE_OFF, self.h / 2), "right": QPointF(self.w + SIDE_OFF, self.h / 2)}

    def _side_at(self, pos: QPointF):
        if not self._show_sides():
            return None
        for side, c in self._side_centres().items():
            if QLineF(c, pos).length() <= SIDE_R + 3:
                return side
        return None

    def _handle_rect(self) -> QRectF:
        return QRectF(self.w - HANDLE / 2, self.h - HANDLE / 2, HANDLE, HANDLE)

    # ------------------------------------------------------------ painting
    def paint(self, p: QPainter, option, widget=None):
        n = self.flow.project.nodes.get(self.node_id)
        if n is None:
            return
        exporting = self.flow.exporting
        selected = self.isSelected() and not exporting
        fill = QColor(n.color)
        r = self.rect()
        p.setRenderHint(QPainter.Antialiasing)

        # connection highlight: coloured halo, or faded if not part of it
        role = self.flow.highlight_role("n", self.node_id)
        if self.flow.highlight and role is None:
            p.setOpacity(HL_DIM)
        elif (self.flow.filter_ids is not None and n.is_task and self.node_id not in self.flow.filter_ids
              and not exporting):
            p.setOpacity(HL_DIM)               # filtered out by the search / filter bar
        rings = {"origin": [HL_ORIGIN], "up": [HL_UP], "down": [HL_DOWN],
                 "both": [HL_UP, HL_DOWN], "inside": [HL_IN]}.get(role, [])
        for k, col in enumerate(rings):
            grow = 5 + 5 * (len(rings) - 1 - k)
            halo = QColor(col)
            halo.setAlpha(55)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawRoundedRect(r.adjusted(-grow - 4, -grow - 4, grow + 4, grow + 4), 12, 12)
            p.setPen(QPen(col, 3.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-grow, -grow, grow, grow), 8, 8)

        if n.kind == "note":
            fold = 16
            path = QPainterPath()
            path.moveTo(0, 0)
            path.lineTo(r.right() - fold, 0)
            path.lineTo(r.right(), fold)
            path.lineTo(r.right(), r.bottom())
            path.lineTo(0, r.bottom())
            path.closeSubpath()
            if not exporting:
                p.fillPath(path.translated(2, 3), QColor(0, 0, 0, 22))   # soft shadow
            p.setPen(QPen(SELECT if selected else fill.darker(118), 2 if selected else 1))
            p.setBrush(fill)
            p.drawPath(path)
            corner = QPolygonF([QPointF(r.right() - fold, 0), QPointF(r.right() - fold, fold),
                                QPointF(r.right(), fold)])
            p.setBrush(fill.darker(110))
            p.setPen(QPen(fill.darker(125), 1))
            p.drawPolygon(corner)
            text_rect = r.adjusted(10, 8, -fold - 2, -8)
            align = Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap
        else:
            p.setPen(QPen(SELECT if selected else border_for(fill), 2.2 if selected else 1.6))
            p.setBrush(fill)
            p.drawRoundedRect(r.adjusted(0.8, 0.8, -0.8, -0.8), 4, 4)
            text_rect = r.adjusted(10, 8, -10, -8)
            align = Qt.AlignCenter | Qt.TextWordWrap

        # schedule lines at the bottom of task boxes:
        #   "1 Dec → 7 Dec · Due 9 Dec"  (or "Start 1 Dec · End 7 Dec")  and people
        f = px_font(8)
        fm = QFontMetricsF(f)
        label_fm = QFontMetricsF(px_font(n.font_size))
        label_h = label_fm.boundingRect(text_rect, int(align), n.text or "X").height()
        room = r.height() - 14 - label_h
        # always keep at least one schedule line; the label gets what's left
        lines = self._schedule_lines(n, r.width() - 12, max(1, int(room // fm.height())))
        if lines:
            p.setFont(f)
            muted = MUTED if text_color_for(fill) == TEXT_DARK else QColor("#E5E7EB")
            bottom = r.bottom() - 5
            for text, flag in reversed(lines):
                line_rect = QRectF(r.left() + 6, bottom - fm.height(), r.width() - 12, fm.height())
                p.setPen(LATE if flag == "late" else OVERLAP_C if flag == "overlap" else muted)
                p.drawText(line_rect, Qt.AlignCenter, fm.elidedText(text, Qt.ElideRight, line_rect.width()))
                bottom = line_rect.top()
            text_rect.setBottom(bottom - 2)

        if self._tracking():
            self._paint_tracking(p, n, fill)
            # move the label clear of the tick row, as far as the box has room for
            need = QFontMetricsF(px_font(n.font_size)).boundingRect(
                text_rect, int(align), n.text or "X").height()
            text_rect.setTop(text_rect.top() + min(10.0, max(0.0, text_rect.height() - need)))

        if not self.editing and n.text:
            f = px_font(n.font_size)
            f.setStrikeOut(n.done and self._tracking())
            p.setFont(f)
            p.setPen(text_color_for(fill) if not (n.done and self._tracking()) else MUTED)
            if QFontMetricsF(f).boundingRect(text_rect, int(align), n.text).height() > text_rect.height():
                align = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap   # cramped: show the first lines
            p.drawText(text_rect, align, n.text)

        if selected:
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(SELECT)
            p.drawRect(self._handle_rect())

        if self._show_sides():
            for side, c in self._side_centres().items():
                hot = side == self._hover_side
                p.setPen(QPen(SELECT, 1.5))
                p.setBrush(SELECT if hot else QColor("white"))
                p.drawEllipse(c, SIDE_R, SIDE_R)
                p.setPen(QPen(QColor("white") if hot else SELECT, 1.8))
                p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))

    # ------------------------------------------------- task tracking marks
    def _tracking(self) -> bool:
        n = self.flow.project.nodes.get(self.node_id)
        return bool(n and n.is_task and self.flow.project.settings.show_ticks)

    def _tick_rect(self) -> QRectF:
        return QRectF(4, 4, 2 * TICK_R + 6, 2 * TICK_R + 6)

    def _paint_tracking(self, p: QPainter, n, fill: QColor):
        """Tick circle (top left), labels beside it, priority badge (top right)."""
        tr = self._tick_rect()
        draw_status(p, tr.center(), n.status)
        x = tr.right() + 3
        top = tr.center().y() - 3
        right_limit = self.rect().right() - (26 if n.priority in ("urgent", "important", "low") else 6)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        for name in n.labels:
            if x + 18 > right_limit:
                break
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.flow.project.label_color(name)))
            p.drawRoundedRect(QRectF(x, top, 18, 6), 3, 3)
            x += 21
        p.restore()
        draw_priority(p, QRectF(self.rect().right() - 24, 6, 18, 12), n.priority)

    def on_tick(self, pos: QPointF) -> bool:
        return self._tracking() and self._tick_rect().contains(pos)

    def _schedule_lines(self, n, width: float, max_lines: int = 3) -> list[tuple[str, bool]]:
        """Text lines under the box label: [(text, is_late), ...].

        Pieces (dates, due date, people) share a line when they fit, otherwise
        wrap onto extra lines; on small boxes the later pieces are dropped
        first so the dates always win."""
        p = self.flow.project
        s = p.settings
        if not n.is_task:
            return []
        fm = QFontMetricsF(px_font(8))
        fits = lambda t: fm.horizontalAdvance(t) <= width
        show_dates = n.show_dates == "show" or (n.show_dates == "default" and s.show_schedule)
        pieces: list[tuple[str, bool]] = []
        if show_dates and n.start:
            end = p.end_date(n.id)
            short = f"{fmt_day(n.start)} → {fmt_day(end)}"
            labelled = f"Start {fmt_day(n.start)} · End {fmt_day(end)}"
            pieces.append((labelled if s.box_date_style == "labelled" and fits(labelled) else short, None))
        if show_dates and n.deadline:
            slack = p.slack(n.id)
            late = slack is not None and slack < 0
            pieces.append((("⚠ " if late else "") + f"Due {fmt_day(n.deadline)}",
                           "late" if late else None))
        if show_dates and n.start and s.flag_overlaps:
            ov = max([d for (a, b), d in p.overlaps().items() if b == n.id], default=0)
            if ov:
                pieces.append((f"⧉ overlaps {ov}d", "overlap"))
        if n.checklist and s.show_ticks:
            done = sum(1 for _, c in n.checklist if c)
            pieces.append((f"☑ {done}/{len(n.checklist)}", None))
        names = p.person_names(n.people) if s.show_people else []
        if names:
            pieces.append((", ".join(names), None))
        lines: list[tuple[str, str | None]] = []
        for text, flag in pieces:
            if lines and fits(lines[-1][0] + " · " + text):
                lines[-1] = (lines[-1][0] + " · " + text, lines[-1][1] or flag)
            else:
                lines.append((text, flag))
        return lines[:max(0, max_lines)]

    # -------------------------------------------------------------- mouse
    def _on_handle(self, pos: QPointF) -> bool:
        return self.isSelected() and self._handle_rect().adjusted(-3, -3, 3, 3).contains(pos)

    def hoverEnterEvent(self, e):
        self.prepareGeometryChange()   # shape grows to include the side buttons
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self.prepareGeometryChange()
        self._hover = False
        self._hover_side = None
        self.update()
        super().hoverLeaveEvent(e)

    def hoverMoveEvent(self, e):
        # The mouse pointer itself is set in one place (FlowView.update_cursor)
        # so it never flickers or vanishes over boxes.
        side = self._side_at(e.pos())
        if side != self._hover_side:
            self._hover_side = side
            self.setToolTip("Click: add a linked box here, or link to the box next to it\n"
                            "Shift+click: always add a new box" if side else "")
            self.update()
        if not side:
            n = self.flow.project.nodes.get(self.node_id)
            tip = ""
            if n is not None and self._tracking():
                if self.on_tick(e.pos()):
                    tip = (f"{STATUSES[n.status]} – click to "
                           + ("un-tick" if n.done else "tick off") + "  (X)")
                elif e.pos().y() < 20:
                    bits = []
                    if n.labels:
                        bits.append("Labels: " + ", ".join(n.labels))
                    if n.priority != "medium":
                        bits.append("Priority: " + PRIORITIES[n.priority])
                    tip = "\n".join(bits)
            if tip != self.toolTip():
                self.setToolTip(tip)
        super().hoverMoveEvent(e)

    def cursor_at(self, pos: QPointF):
        if self._side_at(pos) or self.on_tick(pos):
            return Qt.PointingHandCursor
        if self._on_handle(pos):
            return Qt.SizeFDiagCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, e):
        side = self._side_at(e.pos())
        if e.button() == Qt.LeftButton and side:
            e.accept()
            self.flow.extend_from(self.node_id, side,
                                  force_new=bool(e.modifiers() & Qt.ShiftModifier))
            return
        if not self.rect().contains(e.pos()) and not self._on_handle(e.pos()):
            e.ignore()          # click in the halo: let whatever is underneath have it
            return
        if e.button() == Qt.LeftButton and self.on_tick(e.pos()):
            e.accept()          # tick it off (or back on) without selecting or dragging
            self._ticking = True
            n = self.node
            self.flow.project.set_done([self.node_id], not n.done)
            return
        if e.button() == Qt.LeftButton and self._on_handle(e.pos()):
            self._resizing = True
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._resizing:
            snap_on = self.flow.project.settings.snap
            w = max(MIN_W, snap(e.pos().x()) if snap_on else e.pos().x())
            h = max(MIN_H, snap(e.pos().y()) if snap_on else e.pos().y())
            self.prepareGeometryChange()
            self.w, self.h = w, h
            self.update()
            self.update_edges()
            self.flow.schedule_reroute()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._resizing:
            self._resizing = False
            self.flow.project.update_node(self.node_id, w=self.w, h=self.h)
            return
        if getattr(self, "_ticking", False):    # Qt would select the box on release
            self._ticking = False
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.flow.start_text_edit(self)

    def itemChange(self, change, value):
        if (change == QGraphicsItem.ItemPositionChange and not self.flow._syncing
                and self.flow.project.settings.snap):
            return QPointF(snap(value.x()), snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.update_edges()
            self.flow.schedule_rect_update()
            self.flow.schedule_reroute()
        return super().itemChange(change, value)

    def update_edges(self):
        for e in list(self.edges):
            e.update_path()


# ============================================================================
FRAME_TITLE_H = 34     # height of a boundary's title strip (its drag handle)
FRAME_EDGE = 8         # width of the grabbable border of a boundary

PEN_STYLES = {"solid": Qt.SolidLine, "dashed": Qt.DashLine, "dotted": Qt.DotLine}


FRAME_GRAB = 7         # how close (px) to a boundary edge counts as grabbing it
FRAME_CORNER = 5       # half-size of a corner handle
FRAME_ALIGN = 8        # a dragged corner snaps level with its neighbours within this
FRAME_ROUND = 12       # corner rounding, the same as arrow bends


def _seg_dist(p: QPointF, a: QPointF, b: QPointF) -> tuple[float, QPointF]:
    """Distance from p to the segment a-b, and the nearest point on it."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / L2))
    q = QPointF(a.x() + t * dx, a.y() + t * dy)
    return math.hypot(p.x() - q.x(), p.y() - q.y()), q


class FrameItem(NodeItem):
    """A boundary: a labelled, tinted frame drawn behind boxes to mark a
    sub-section of the flow.

    * Drag the title strip to move it; everything wholly inside comes along.
    * Its corners are rounded like arrow bends.
    * Its outline is reshaped like a hand-routed arrow: drag an edge to slide
      it, drag a corner to move it, drag the dot in the middle of an edge (or
      double-click the edge) to split it into two, double-click a corner to
      remove it.  Edges always stay straight.
    * The inside is "see-through" for the mouse, so you can still click
      boxes, double-click to add one, or drag-select in it.

    A boundary with no custom outline is a plain rounded rectangle of w x h;
    the first reshape turns it into corners stored in Node.outline.
    """

    def __init__(self, flow, node_id):
        self._members: list[NodeItem] = []
        self._last = None
        self._live: list[QPointF] | None = None   # outline while it's being reshaped
        self._reshape = None                      # what is being dragged: dict or None
        super().__init__(flow, node_id)

    def sync(self):
        self.prepareGeometryChange()
        super().sync()                           # z comes from the node, like any box

    # ---------------------------------------------------------- geometry
    def custom(self) -> bool:
        n = self.flow.project.nodes.get(self.node_id)
        return self._live is not None or bool(n and len(n.outline) >= 3)

    def corners(self) -> list[QPointF]:
        """Outline corners in item coordinates (clockwise from top-left for a plain one)."""
        if self._live is not None:
            return self._live
        n = self.flow.project.nodes.get(self.node_id)
        if n and len(n.outline) >= 3:
            return [QPointF(x, y) for x, y in n.outline]
        return [QPointF(0, 0), QPointF(self.w, 0), QPointF(self.w, self.h), QPointF(0, self.h)]

    def outline_path(self) -> QPainterPath:
        """The outline with its corners rounded the same way as arrow bends."""
        c = [(q.x(), q.y()) for q in self.corners()]
        # a closed loop: start and finish half-way along the last edge so the
        # first corner gets rounded too
        m = ((c[-1][0] + c[0][0]) / 2, (c[-1][1] + c[0][1]) / 2)
        p = QPainterPath()
        for cmd in routing.rounded_segments([m] + c + [m], FRAME_ROUND):
            if cmd[0] == "M":
                p.moveTo(*cmd[1])
            elif cmd[0] == "L":
                p.lineTo(*cmd[1])
            else:
                p.quadTo(QPointF(*cmd[1]), QPointF(*cmd[2]))
        p.closeSubpath()
        return p

    def _bbox(self) -> QRectF:
        return QPolygonF(self.corners()).boundingRect()

    def title_rect(self) -> QRectF:
        b = self._bbox()
        return QRectF(b.left(), b.top(), b.width(), FRAME_TITLE_H)

    def title_path(self) -> QPainterPath:
        """The part of the title strip that lies inside the outline."""
        strip = QPainterPath()
        strip.addRect(self.title_rect())
        return strip.intersected(self.outline_path())

    def title_text_rect(self) -> QRectF:
        return self.title_path().boundingRect()

    def _mids(self) -> list[QPointF]:
        """Split handles: the middle of every edge long enough to split."""
        c = self.corners()
        out = []
        for i in range(len(c)):
            a, b = c[i], c[(i + 1) % len(c)]
            out.append((a + b) / 2 if QLineF(a, b).length() > 4 * FRAME_CORNER + 16 else None)
        return out

    def boundingRect(self) -> QRectF:
        return self._bbox().adjusted(-FRAME_GRAB - 4, -FRAME_GRAB - 4, FRAME_GRAB + 4, FRAME_GRAB + 4)

    def shape(self) -> QPainterPath:
        # only the border band and the title strip catch the mouse
        st = QPainterPathStroker()
        st.setWidth(2 * FRAME_GRAB)
        p = st.createStroke(self.outline_path()).united(self.title_path())
        if self.isSelected():
            # united, not added: an added rect over the border would cut a hole in it
            handles = QPainterPath()
            handles.setFillRule(Qt.WindingFill)
            for c in self.corners():
                handles.addRect(QRectF(c.x() - FRAME_CORNER - 2, c.y() - FRAME_CORNER - 2,
                                       2 * FRAME_CORNER + 4, 2 * FRAME_CORNER + 4))
            p = p.united(handles)
        return p

    def _show_sides(self) -> bool:
        return False

    def _on_handle(self, pos: QPointF) -> bool:
        return False            # no resize corner: the outline itself is the handle

    def hit(self, pos: QPointF):
        """("corner", i) / ("split", i) / ("edge", i) / ("title", None) / None."""
        c = self.corners()
        if self.isSelected():
            for i, q in enumerate(c):
                if abs(pos.x() - q.x()) <= FRAME_CORNER + 2 and abs(pos.y() - q.y()) <= FRAME_CORNER + 2:
                    return "corner", i
            for i, m in enumerate(self._mids()):
                if m is not None and QLineF(pos, m).length() <= FRAME_CORNER + 1:
                    return "split", i
        best = None
        for i in range(len(c)):
            d, _ = _seg_dist(pos, c[i], c[(i + 1) % len(c)])
            if d <= FRAME_GRAB and (best is None or d < best[0]):
                best = (d, i)
        if best:
            return "edge", best[1]
        if self.title_path().contains(pos):
            return "title", None
        return None

    # ------------------------------------------------------------ paint
    def paint(self, p: QPainter, option, widget=None):
        n = self.flow.project.nodes.get(self.node_id)
        if n is None:
            return
        selected = self.isSelected() and not self.flow.exporting
        role = self.flow.highlight_role("n", self.node_id)
        if self.flow.highlight and role is None:
            p.setOpacity(HL_DIM)
        base = QColor(n.color)
        pastel = base.lightness() > 200
        body = QColor(base)
        body.setAlpha(70 if pastel else 26)
        strip = QColor(base)
        strip.setAlpha(170 if pastel else 70)
        border = base.darker(150 if pastel else 110)
        path = self.outline_path()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(body)
        p.drawPath(path)
        p.setBrush(strip)
        p.drawPath(self.title_path())
        if role in ("origin", "inside") and not selected:
            border = HL_IN                     # the highlighted boundary (and ones inside it)
        pen = QPen(SELECT if selected else border,
                   2.4 if selected or role == "origin" else 1.6,
                   PEN_STYLES.get(n.line, Qt.SolidLine), Qt.FlatCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        tr = self.title_text_rect()
        if not self.editing and tr.width() > 24:
            f = px_font(n.font_size + 2, bold=True)
            p.setFont(f)
            p.setPen(TEXT_DARK if pastel else border.darker(120))
            fm = QFontMetricsF(f)
            title = n.text or "Boundary"
            side = {"center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(n.align, Qt.AlignLeft)
            p.drawText(tr.adjusted(12, 0, -12, 0), Qt.AlignVCenter | side,
                       fm.elidedText(" ".join(title.split()), Qt.ElideRight, tr.width() - 24))
        if selected:                             # corner handles and split dots
            p.setOpacity(1.0)
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(SELECT)
            for c in self.corners():
                p.drawRect(QRectF(c.x() - FRAME_CORNER, c.y() - FRAME_CORNER,
                                  2 * FRAME_CORNER, 2 * FRAME_CORNER))
            p.setPen(QPen(SELECT, 1.5))
            p.setBrush(QColor("white"))
            for m in self._mids():
                if m is not None:
                    p.drawEllipse(m, FRAME_CORNER - 0.5, FRAME_CORNER - 0.5)

    def cursor_at(self, pos: QPointF):
        h = self.hit(pos)
        if h is None:
            return Qt.ArrowCursor
        kind, i = h
        if kind == "corner":
            return Qt.CrossCursor
        if kind == "split":
            return Qt.PointingHandCursor
        if kind == "edge":
            c = self.corners()
            a, b = c[i], c[(i + 1) % len(c)]
            if abs(a.y() - b.y()) < 1:
                return Qt.SizeVerCursor
            if abs(a.x() - b.x()) < 1:
                return Qt.SizeHorCursor
            return Qt.SizeAllCursor
        return Qt.SizeAllCursor                  # title strip: move

    # ------------------------------------------------------- membership
    def members(self) -> list[NodeItem]:
        """Everything wholly inside this boundary (boxes, notes, smaller boundaries)."""
        if not self.custom():
            r = self.scene_rect().adjusted(-1, -1, 1, 1)
            return [it for nid, it in self.flow.node_items.items()
                    if it is not self and r.contains(it.scene_rect())]
        area = self.mapToScene(self.outline_path())
        out = []
        for it in self.flow.node_items.values():
            if it is self:
                continue
            if isinstance(it, FrameItem):
                inside = area.contains(it.mapToScene(it.outline_path()))
            else:
                inside = area.contains(it.scene_rect().adjusted(1, 1, -1, -1))
            if inside:
                out.append(it)
        return out

    # ------------------------------------------------------------ mouse
    def _snap_pt(self, pos: QPointF) -> QPointF:
        if not self.flow.project.settings.snap:
            return QPointF(pos)
        sp = self.pos() + pos
        return QPointF(snap(sp.x()), snap(sp.y())) - self.pos()

    def mousePressEvent(self, e):
        h = self.hit(e.pos()) if e.button() == Qt.LeftButton else None
        if h and h[0] in ("corner", "split", "edge"):
            if not self.isSelected():
                if not e.modifiers() & Qt.ShiftModifier:
                    self.scene().clearSelection()
                self.setSelected(True)
            kind, i = h
            pts = [QPointF(q) for q in self.corners()]
            if kind == "split":                   # a new corner in the middle, dragged at once
                pts.insert(i + 1, (pts[i] + pts[(i + 1) % len(pts)]) / 2)
                kind, i = "corner", i + 1
            self.prepareGeometryChange()
            self._live = pts
            self._reshape = {"kind": kind, "i": i, "start": QPointF(e.pos()),
                             "orig": [QPointF(q) for q in pts]}
            e.accept()
            self.update()
            return
        if e.button() == Qt.LeftButton:
            # selected members are moved by Qt itself; take the rest along
            self._members = [m for m in self.members() if not m.isSelected()]
            self._last = self.pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        r = self._reshape
        if r is None:
            super().mouseMoveEvent(e)
            return
        orig, i = r["orig"], r["i"]
        n = len(orig)
        pts = [QPointF(q) for q in orig]
        if r["kind"] == "corner":
            q = self._snap_pt(e.pos())
            for nb in (orig[i - 1], orig[(i + 1) % n]):   # line up with neighbours
                if abs(q.x() - nb.x()) < FRAME_ALIGN:
                    q.setX(nb.x())
                if abs(q.y() - nb.y()) < FRAME_ALIGN:
                    q.setY(nb.y())
            pts[i] = q
        else:                                    # slide the edge along its normal
            a, b = orig[i], orig[(i + 1) % n]
            d = e.pos() - r["start"]
            ex, ey = b.x() - a.x(), b.y() - a.y()
            L = math.hypot(ex, ey) or 1.0
            nx, ny = -ey / L, ex / L
            k = d.x() * nx + d.y() * ny
            move = QPointF(nx * k, ny * k)
            if self.flow.project.settings.snap:  # keep level edges on the grid
                if abs(ey) < 1:
                    move.setY(self._snap_pt(QPointF(0, a.y() + move.y())).y() - a.y())
                elif abs(ex) < 1:
                    move.setX(self._snap_pt(QPointF(a.x() + move.x(), 0)).x() - a.x())
            pts[i] = a + move
            pts[(i + 1) % n] = b + move
        self.prepareGeometryChange()
        self._live = pts
        self.update()

    def mouseReleaseEvent(self, e):
        if self._reshape is not None:
            self._reshape = None
            self.commit_outline(self._live)
            return
        super().mouseReleaseEvent(e)
        self._members, self._last = [], None

    def mouseDoubleClickEvent(self, e):
        h = self.hit(e.pos())
        kind = h[0] if h else None
        c = [QPointF(q) for q in self.corners()]
        if kind == "corner" and len(c) > 3:      # remove a corner
            del c[h[1]]
            self.commit_outline(c)
        elif kind == "edge":                     # split the edge where clicked
            i = h[1]
            _, q = _seg_dist(e.pos(), c[i], c[(i + 1) % len(c)])
            c.insert(i + 1, self._snap_pt(q) if self.flow.project.settings.snap else q)
            self.commit_outline(c)
        elif self.title_path().contains(e.pos()):
            self.flow.start_text_edit(self)

    def commit_outline(self, pts):
        """Save a new outline (item coordinates) as one undo step."""
        self.prepareGeometryChange()
        self._live = None
        if not pts:
            self.update()
            return
        clean = []
        for q in pts:                             # drop corners dragged onto each other
            if not clean or QLineF(q, clean[-1]).length() > 1:
                clean.append(q)
        if len(clean) > 1 and QLineF(clean[0], clean[-1]).length() <= 1:
            clean.pop()
        poly = QPolygonF(clean)
        b = poly.boundingRect()
        area = abs(sum(clean[k].x() * clean[(k + 1) % len(clean)].y()
                       - clean[(k + 1) % len(clean)].x() * clean[k].y()
                       for k in range(len(clean)))) / 2 if len(clean) >= 3 else 0
        if len(clean) < 3 or area < MIN_W * MIN_H / 2:
            self.flow.message.emit("That would make the boundary too small to keep.")
            self.update()
            return
        x, y = self.pos().x() + b.left(), self.pos().y() + b.top()
        rel = [[round(q.x() - b.left(), 2), round(q.y() - b.top(), 2)] for q in clean]
        plain = (len(rel) == 4 and {tuple(c) for c in rel}
                 == {(0, 0), (b.width(), 0), (b.width(), b.height()), (0, b.height())})
        self.flow.project.update_node(self.node_id, x=x, y=y, w=b.width(), h=b.height(),
                                      outline=[] if plain else rel)
        self.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedChange:
            self.prepareGeometryChange()          # corner handles join / leave the shape
        result = super().itemChange(change, value)
        if change == QGraphicsItem.ItemPositionHasChanged and self._last is not None:
            delta = self.pos() - self._last
            self._last = self.pos()
            if self._members and (delta.x() or delta.y()):
                self.flow._syncing = True          # members keep their exact offsets
                try:
                    for m in self._members:
                        m.setPos(m.pos() + delta)
                finally:
                    self.flow._syncing = False
        return result


# ============================================================================
class EdgeItem(QGraphicsItem):
    """An arrow from one NodeItem to another.  Drawn in board coordinates.

    Arrows can be routed by hand like PCB traces: drag a straight run to
    slide it sideways, drag a bend to move it, double-click to add a bend,
    double-click a bend to remove it.  Hand-routed arrows keep their bends
    (style "manual"); choose another route style in the side panel to go
    back to automatic routing.
    """
    GAP = 6           # half-size of the break where this arrow passes under another
    BOX_GAP = 6       # clearance kept around boxes this arrow doesn't connect to

    def __init__(self, flow: "FlowScene", edge_id: int, src: NodeItem, dst: NodeItem):
        super().__init__()
        self.flow = flow
        self.edge_id = edge_id
        self.src, self.dst = src, dst
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(self.edge.z)     # shared stacking order (Project.set_layers)
        self._path = QPainterPath()
        self._head = QPolygonF()
        self._label_rect = QRectF()
        self._bounds = QRectF()
        self.pts: list[tuple[float, float]] = []   # the drawn route, port to port
        self.gaps: list[QRectF] = []               # areas left blank (crossings, other boxes)
        self._drag = None                          # hand-routing in progress
        self.update_path()

    @property
    def edge(self):
        return self.flow.project.edges.get(self.edge_id)

    def _rects(self):
        s, t = self.src.scene_rect(), self.dst.scene_rect()
        return (s.x(), s.y(), s.width(), s.height()), (t.x(), t.y(), t.width(), t.height())

    def _waypoints(self):
        """Bends for a manual arrow.  If both of its boxes are being dragged
        together, the bends travel with them."""
        if self._drag and self._drag.get("wps") is not None:
            return self._drag["wps"]
        e = self.edge
        wps = [tuple(p) for p in e.points]
        a, b = self.flow.project.nodes.get(e.src), self.flow.project.nodes.get(e.dst)
        if wps and a and b:
            da = (self.src.x() - a.x, self.src.y() - a.y)
            db = (self.dst.x() - b.x, self.dst.y() - b.y)
            if da == db and da != (0, 0):
                wps = [(x + da[0], y + da[1]) for x, y in wps]
        return wps

    def update_path(self):
        e = self.edge
        if e is None:
            return
        self.prepareGeometryChange()
        s, t = self._rects()
        if e.style == "manual" or (self._drag and self._drag.get("wps") is not None):
            pts = routing.manual_route(s, t, self._waypoints())
        else:
            obstacles = []
            if e.style == "auto":
                for item in self.flow.node_items.values():
                    if item is not self.src and item is not self.dst \
                            and not isinstance(item, FrameItem):
                        r = item.scene_rect()
                        obstacles.append((r.x(), r.y(), r.width(), r.height()))
            pts = routing.route(s, t, e.style, obstacles)
        # drop zero-length steps so the arrow head always has a direction
        clean = [pts[0]]
        for q in pts[1:]:
            if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 0.5:
                clean.append(q)
        if len(clean) < 2:
            clean = [pts[0], (pts[0][0] + 0.01, pts[0][1] + 0.01)]
        pts = clean
        self.pts = pts

        # arrow head at the last point, pointing along the last segment
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        length = math.hypot(x1 - x0, y1 - y0) or 1
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        bx, by = x1 - ux * ARROW_LEN, y1 - uy * ARROW_LEN
        self._head = QPolygonF([QPointF(x1, y1),
                                QPointF(bx - uy * ARROW_W / 2, by + ux * ARROW_W / 2),
                                QPointF(bx + uy * ARROW_W / 2, by - ux * ARROW_W / 2)])
        line_pts = pts[:-1] + [(x1 - ux * (ARROW_LEN - 1), y1 - uy * (ARROW_LEN - 1))]

        path = QPainterPath()
        for cmd in routing.rounded_segments(line_pts, 12):
            if cmd[0] == "M":
                path.moveTo(*cmd[1])
            elif cmd[0] == "L":
                path.lineTo(*cmd[1])
            else:
                path.quadTo(QPointF(*cmd[1]), QPointF(*cmd[2]))
        self._path = path

        # label sits on the middle of the longest segment
        self._label_rect = QRectF()
        if e.label:
            fm = QFontMetricsF(px_font(9))
            tw = min(220, fm.horizontalAdvance(e.label) + 12)
            th = fm.height() + 4
            boxes = [it.scene_rect().adjusted(-4, -4, 4, 4) for it in self.flow.node_items.values()
                     if not isinstance(it, FrameItem)]
            # longest run first, middle first; take the first spot clear of every box
            segs = sorted(zip(pts, pts[1:]), key=lambda s: -math.hypot(s[1][0] - s[0][0],
                                                                       s[1][1] - s[0][1]))
            spots = [((a[0] + (c[0] - a[0]) * f), (a[1] + (c[1] - a[1]) * f))
                     for a, c in segs for f in (0.5, 0.35, 0.65, 0.2, 0.8)]
            x, y = spots[0]
            for sx, sy in spots:
                r = QRectF(sx - tw / 2, sy - th / 2, tw, th)
                if not any(r.intersects(b) for b in boxes):
                    x, y = sx, sy
                    break
            self._label_rect = QRectF(x - tw / 2, y - th / 2, tw, th)

        self._bounds = (path.boundingRect() | self._head.boundingRect() | self._label_rect
                        ).adjusted(-10, -10, 10, 10)
        self.flow.schedule_gaps()
        self.update()

    def boundingRect(self) -> QRectF:
        return self._bounds

    def shape(self) -> QPainterPath:
        st = QPainterPathStroker()
        st.setWidth(12)
        p = st.createStroke(self._path)
        p.addPolygon(self._head)
        if not self._label_rect.isNull():
            p.addRect(self._label_rect)
        return p

    def paint(self, p: QPainter, option, widget=None):
        e = self.edge
        if e is None:
            return
        selected = self.isSelected() and not self.flow.exporting
        role = self.flow.highlight_role("e", self.edge_id)
        if self.flow.highlight and role is None:
            p.setOpacity(HL_DIM)
        hl = {"up": HL_UP, "down": HL_DOWN, "both": HL_DOWN, "inside": HL_IN}.get(role)
        color = SELECT if selected else hl if hl is not None else QColor(e.color)
        p.setRenderHint(QPainter.Antialiasing)
        p.save()
        if self.gaps and not selected:
            # leave blank breaks where this arrow passes under another arrow or
            # behind a box it isn't connected to
            clip = QPainterPath()
            clip.addRect(self._bounds)
            holes = QPainterPath()
            for g in self.gaps:
                holes.addRect(g)
            p.setClipPath(clip.subtracted(holes))
        style = (PEN_STYLES[e.line] if e.line in PEN_STYLES
                 else Qt.SolidLine if e.dependency else Qt.DashLine)     # "auto": dashed = drawing only
        pen = QPen(color, 2.6 if selected else 3.2 if hl is not None else 2.0, style,
                   Qt.FlatCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(self._path)
        p.setPen(QPen(color, 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(color)
        p.drawPolygon(self._head)
        p.restore()
        if e.dependency and e.link == "par":
            self._paint_parallel_mark(p, color)
        if e.label:
            p.setPen(QPen(QColor(e.color).lighter(130), 1))
            p.setBrush(QColor("white"))
            p.drawRoundedRect(self._label_rect, 4, 4)
            p.setFont(px_font(9))
            p.setPen(TEXT_DARK)
            fm = QFontMetricsF(px_font(9))
            p.drawText(self._label_rect, Qt.AlignCenter,
                       fm.elidedText(e.label, Qt.ElideRight, self._label_rect.width() - 8))
        if selected:
            self._paint_handles(p)

    def _paint_parallel_mark(self, p, color):
        """'∥' across the arrow: the boxes follow on in the flow but are
        allowed to run at the same time."""
        segs = list(zip(self.pts, self.pts[1:]))
        if not segs:
            return
        (x0, y0), (x1, y1) = max(segs, key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
        length = math.hypot(x1 - x0, y1 - y0) or 1
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not self._label_rect.isNull() and self._label_rect.contains(QPointF(cx, cy)):
            cx, cy = x0 + (x1 - x0) * 0.25, y0 + (y1 - y0) * 0.25
        p.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap))
        for off in (-3.5, 3.5):
            bx, by = cx + ux * off, cy + uy * off
            # bars lean slightly so they read as "parallel" rather than "stop"
            dx, dy = -uy * 7 + ux * 2.5, ux * 7 + uy * 2.5
            p.drawLine(QPointF(bx - dx, by - dy), QPointF(bx + dx, by + dy))

    def _paint_handles(self, p):
        """Grips shown on a selected arrow: squares on straight runs (drag
        sideways), circles on bends (drag anywhere)."""
        for (x0, y0), (x1, y1) in zip(self.pts, self.pts[1:]):
            if math.hypot(x1 - x0, y1 - y0) < 24:
                continue
            c = QPointF((x0 + x1) / 2, (y0 + y1) / 2)
            p.setPen(QPen(SELECT, 1.5))
            p.setBrush(QColor("white"))
            p.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        for q in self.pts[1:-1]:
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(SELECT)
            p.drawEllipse(QPointF(*q), 5, 5)

    # ------------------------------------------------------- hand routing
    def hit(self, pos: QPointF):
        """('bend', index) / ('run', segment index, orientation) / None."""
        q = (pos.x(), pos.y())
        for k, b in enumerate(self.pts[1:-1], start=1):
            if math.hypot(b[0] - q[0], b[1] - q[1]) <= 8:
                return ("bend", k)
        i = routing.nearest_segment(self.pts, q, 8)
        if i is None:
            return None
        a, b = self.pts[i], self.pts[i + 1]
        kind = "h" if abs(a[1] - b[1]) < 0.5 else "v" if abs(a[0] - b[0]) < 0.5 else "d"
        return ("run", i, kind)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)          # handles selecting the arrow
        if e.button() != Qt.LeftButton:
            return
        h = self.hit(e.scenePos())
        if h:
            self._drag = {"hit": h, "start": e.scenePos(), "base": list(self.pts),
                          "wps": None, "moved": False}
        e.accept()

    def mouseMoveEvent(self, e):
        d = self._drag
        if not d:
            return
        delta = e.scenePos() - d["start"]
        if not d["moved"] and delta.manhattanLength() < 3:
            return
        d["moved"] = True
        base = d["base"]
        snap_on = self.flow.project.settings.snap
        if d["hit"][0] == "bend":
            k = d["hit"][1]
            nx, ny = base[k][0] + delta.x(), base[k][1] + delta.y()
            if snap_on:
                nx, ny = snap(nx), snap(ny)
            wps = list(base[1:-1])
            wps[k - 1] = (nx, ny)
        else:
            i = d["hit"][1]
            dx, dy = delta.x(), delta.y()
            if snap_on:     # land the moved run on the grid
                a = base[i]
                dx = snap(a[0] + dx) - a[0]
                dy = snap(a[1] + dy) - a[1]
            wps = routing.drag_segment(base, i, dx, dy)
        d["wps"] = wps
        self.update_path()

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d and d["moved"] and d["wps"] is not None:
            s, t = self._rects()
            wps = routing.tidy(s, t, d["wps"])
            self.flow.project.update_edge(self.edge_id, style="manual",
                                          points=[[round(x, 1), round(y, 1)] for x, y in wps])
        self.update_path()

    def mouseDoubleClickEvent(self, e):
        if self._label_rect.contains(e.scenePos()):
            self.flow.edge_double_clicked.emit(self.edge_id)
            return
        h = self.hit(e.scenePos())
        if not h:
            return
        wps = list(self.pts[1:-1])
        if h[0] == "bend":                       # double-click a bend: remove it
            del wps[h[1] - 1]
        else:                                    # double-click a run: add a bend there
            i = h[1]
            a, b = self.pts[i], self.pts[i + 1]
            q = (e.scenePos().x(), e.scenePos().y())
            if h[2] == "h":
                q = (q[0], a[1])
            elif h[2] == "v":
                q = (a[0], q[1])
            if self.flow.project.settings.snap:
                q = (snap(q[0]) if h[2] != "v" else q[0], snap(q[1]) if h[2] != "h" else q[1])
            wps.insert(i, q)
        self.flow.project.update_edge(self.edge_id, style="manual",
                                      points=[[round(x, 1), round(y, 1)] for x, y in wps])


# ============================================================================
class InlineEditor(QGraphicsTextItem):
    """Type straight into a box.  Esc, Ctrl+Enter or clicking away finishes."""

    def __init__(self, flow: "FlowScene", target: NodeItem):
        super().__init__(target)
        self.flow, self.target = flow, target
        n = target.node
        self.setPlainText(n.text)
        self.setFont(px_font(n.font_size + 2, bold=True) if n.kind == "frame" else px_font(n.font_size))
        self.setDefaultTextColor(text_color_for(QColor(n.color)))
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        opt = self.document().defaultTextOption()
        opt.setAlignment(Qt.AlignLeft if n.kind in ("note", "frame") else Qt.AlignHCenter)
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(opt)
        if n.kind == "frame":
            self.setTextWidth(max(60, target.title_text_rect().width() - 20))
            opt = self.document().defaultTextOption()
            opt.setAlignment({"center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(n.align, Qt.AlignLeft))
            self.document().setDefaultTextOption(opt)
        else:
            self.setTextWidth(max(20, target.w - (34 if n.kind == "note" else 20)))
        self.document().contentsChanged.connect(self._place)
        self._place()

    def _place(self):
        if self.target.node.kind == "frame":
            tl = self.target.title_text_rect().topLeft()
            self.setPos(tl.x() + 8, tl.y() + 4)
            return
        if self.target.node.kind == "note":
            self.setPos(8, 4)
        else:
            h = self.boundingRect().height()
            self.setPos(10, max(2, (self.target.h - h) / 2))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape or (e.key() in (Qt.Key_Return, Qt.Key_Enter)
                                         and e.modifiers() & Qt.ControlModifier):
            self.clearFocus()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        QTimer.singleShot(0, self.flow.finish_text_edit)


# ============================================================================
class FlowScene(QGraphicsScene):
    edge_double_clicked = Signal(int)
    message = Signal(str)
    connect_mode_changed = Signal(bool)

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.node_items: dict[int, NodeItem] = {}
        self.edge_items: dict[int, EdgeItem] = {}
        self.exporting = False
        self.connect_mode = False
        self.sel_order: list[tuple[str, int]] = []
        self.highlight: dict | None = None     # see highlight_connections()
        self.filter_ids: set | None = None     # tasks the search/filter lets through (None = all)
        self._syncing = False
        self._editor: InlineEditor | None = None
        self._peek: QGraphicsPathItem | None = None   # outline shown while picking from a list
        self._connect_src: NodeItem | None = None
        self._temp_line: QGraphicsLineItem | None = None

        self._rect_timer = QTimer(self, singleShot=True, interval=60)
        self._rect_timer.timeout.connect(self.update_scene_rect)
        # other arrows may need a new route when a box moves into their way
        self._reroute_timer = QTimer(self, singleShot=True, interval=40)
        self._reroute_timer.timeout.connect(self.reroute_all)
        # gaps where arrows cross each other or pass behind unrelated boxes
        self._gap_timer = QTimer(self, singleShot=True, interval=30)
        self._gap_timer.timeout.connect(self.compute_gaps)

        project.node_added.connect(self._node_added)
        project.node_changed.connect(self._node_changed)
        project.node_removed.connect(self._node_removed)
        project.edge_added.connect(self._edge_added)
        project.edge_changed.connect(self._edge_changed)
        project.edge_removed.connect(self._edge_removed)
        project.people_changed.connect(self._refresh_all)
        project.settings_changed.connect(self._refresh_all)
        project.reset.connect(self.rebuild)
        self.selectionChanged.connect(self._track_selection)
        self.rebuild()

    # ---------------------------------------------------- mirror the model
    # ------------------------------------------------ connection highlight
    highlight_changed = Signal()

    def highlight_connections(self, nid: int, up=True, down=True, direct=False, loops=False):
        """Colour what a box is connected to: downstream (what it leads to)
        green, upstream (what leads to it) orange.  direct=True stops at the
        boxes one arrow away; otherwise follows the arrows all the way.

        Only flow arrows are followed: "drawing only" arrows (feedback loops,
        notes) would otherwise make everything both up- and downstream.
        loops=True follows those too."""
        p = self.project
        if nid not in p.nodes:
            return
        out: dict = {}
        inn: dict = {}
        for e in p.edges.values():
            if not (e.dependency or loops):
                continue
            out.setdefault(e.src, []).append((e.dst, e.id))
            inn.setdefault(e.dst, []).append((e.src, e.id))

        def walk(adj):
            nodes, edges = set(), set()
            frontier = [nid]
            while frontier:
                nxt = []
                for n in frontier:
                    for m, eid in adj.get(n, []):
                        edges.add(eid)
                        if m != nid and m not in nodes:
                            nodes.add(m)
                            nxt.append(m)
                frontier = [] if direct else nxt
            return nodes, edges

        dn, de = walk(out) if down else (set(), set())
        un, ue = walk(inn) if up else (set(), set())
        self.highlight = {"origin": nid, "down": dn, "up": un, "down_e": de, "up_e": ue,
                          "direct": direct, "loops": loops}
        self._refresh_highlight()
        bits = []
        if up:
            bits.append(f"upstream {len(un)} (orange)")
        if down:
            bits.append(f"downstream {len(dn)} (green)")
        self.message.emit(("Connected – " + ", ".join(bits) +
                           (" · direct links only" if direct else "") + ".  Esc clears."))

    def set_filter_ids(self, ids):
        """Fade back task boxes the search / filter bar doesn't match."""
        ids = None if ids is None else set(ids)
        if ids != self.filter_ids:
            self.filter_ids = ids
            for it in self.node_items.values():
                it.update()

    def highlight_frame(self, fid: int, links=True):
        """Highlight everything inside a boundary (blue) and dim the rest.
        links=True also shows what feeds into it from outside (orange) and
        what it leads to outside (green), one arrow away: its "interface"."""
        p = self.project
        if fid not in p.nodes:
            return
        inside = set(self.frame_contents(fid))
        inside_e, up, dn, up_e, dn_e = set(), set(), set(), set(), set()
        for e in p.edges.values():
            si, di = e.src in inside, e.dst in inside
            if si and di:
                inside_e.add(e.id)
            elif links and e.dependency and si:
                dn.add(e.dst)
                dn_e.add(e.id)
            elif links and e.dependency and di:
                up.add(e.src)
                up_e.add(e.id)
        self.highlight = {"origin": fid, "frame": True, "inside": inside, "inside_e": inside_e,
                          "down": dn, "up": up, "down_e": dn_e, "up_e": up_e,
                          "direct": True, "loops": False}
        self._refresh_highlight()
        boxes = sum(1 for i in inside if p.nodes[i].kind == "box")
        msg = f"Inside “{' '.join((p.nodes[fid].text or 'Boundary').split())}”: {boxes} boxes (blue)"
        if links:
            msg += f", fed by {len(up)} (orange), leads to {len(dn)} (green)"
        self.message.emit(msg + ".  Esc clears.")

    def clear_highlight(self):
        if self.highlight is not None:
            self.highlight = None
            self._refresh_highlight()

    def highlight_role(self, kind: str, i: int):
        return highlight_role(self.highlight, kind, i)

    def highlighted_ids(self):
        h = self.highlight or {}
        nodes = ({h["origin"]} | h["up"] | h["down"] | h.get("inside", set())) if h else set()
        return nodes, (h.get("up_e", set()) | h.get("down_e", set()) | h.get("inside_e", set()))

    def _refresh_highlight(self):
        for it in self.all_items():
            it.update()
        self.highlight_changed.emit()

    def rebuild(self):
        keep = {k for k in self.sel_order}
        self._editor = None
        self._connect_src = None
        self._temp_line = None
        self.clear()
        self.node_items.clear()
        self.edge_items.clear()
        if self.highlight and self.highlight["origin"] not in self.project.nodes:
            self.highlight = None
            self.highlight_changed.emit()
        for nid in sorted(self.project.nodes, key=lambda i: self.project.nodes[i].z):
            self._node_added(nid)   # skips Gantt-only tasks
        for eid in self.project.edges:
            self._edge_added(eid)
        for kind, i in keep:
            item = (self.node_items if kind == "n" else self.edge_items).get(i)
            if item:
                item.setSelected(True)
        self.setSceneRect(QRectF())
        self.update_scene_rect()

    def _node_added(self, nid):
        n = self.project.nodes.get(nid)
        if n is None or not n.on_flow or nid in self.node_items:
            return
        item = FrameItem(self, nid) if n.kind == "frame" else NodeItem(self, nid)
        self.addItem(item)
        self.node_items[nid] = item
        self.schedule_rect_update()
        self.schedule_reroute()

    def schedule_reroute(self):
        self._reroute_timer.start()

    def reroute_all(self):
        for item in self.edge_items.values():
            e = item.edge
            if e and e.style in ("auto", "manual"):
                item.update_path()
        self.compute_gaps()

    def schedule_gaps(self):
        if hasattr(self, "_gap_timer"):
            self._gap_timer.start()

    def compute_gaps(self):
        """Work out where each arrow should be broken:
        * where it passes under another arrow (a short gap each side), and
        * around any box it runs behind or along but isn't connected to,
          so it's obvious it doesn't connect there."""
        G, B = EdgeItem.GAP, EdgeItem.BOX_GAP
        # hidden items (e.g. left out of a "highlighted only" export) don't break arrows
        items = {eid: it for eid, it in self.edge_items.items()
                 if len(it.pts) >= 2 and it.isVisible()}
        cross = routing.crossings({eid: it.pts for eid, it in items.items()},
                                  {eid: it.zValue() for eid, it in items.items()})
        rects = {nid: (n.scene_rect(), n.zValue()) for nid, n in self.node_items.items()
                 if not isinstance(n, FrameItem) and n.isVisible()}   # arrows pass over boundaries freely
        for eid, it in items.items():
            gaps = [QRectF(x - G, y - G, 2 * G, 2 * G) for x, y in cross.get(eid, [])]
            bb = it._bounds
            for nid, (r, z) in rects.items():
                # only boxes in front of the arrow break it; one brought in
                # front of a box simply runs across it
                if nid in (it.src.node_id, it.dst.node_id) or z < it.zValue() or not bb.intersects(r):
                    continue
                if routing.touches_box(it.pts, (r.x(), r.y(), r.width(), r.height()), B / 2):
                    gaps.append(r.adjusted(-B, -B, B, B))
            if gaps != it.gaps:
                it.gaps = gaps
                it.update()

    def _node_changed(self, nid):
        n = self.project.nodes.get(nid)
        item = self.node_items.get(nid)
        if n and n.on_flow and item is None:          # Gantt task put on the board
            self._node_added(nid)
            for e in self.project.edges.values():
                if nid in (e.src, e.dst) and e.id not in self.edge_items:
                    self._edge_added(e.id)
            return
        if n and not n.on_flow and item is not None:  # taken off the board
            for e in list(item.edges):
                self._edge_removed(e.edge_id)
            self._node_removed(nid)
            return
        if item:
            item.sync()
            self.schedule_rect_update()
            self.schedule_reroute()

    def _node_removed(self, nid):
        if self.highlight:
            if nid == self.highlight["origin"]:
                self.clear_highlight()
            else:
                self.highlight["up"].discard(nid)
                self.highlight["down"].discard(nid)
                self.highlight.get("inside", set()).discard(nid)
        item = self.node_items.pop(nid, None)
        if item:
            if self._editor and self._editor.target is item:
                self._editor = None
                item.editing = False
            self.removeItem(item)
            self.schedule_reroute()

    def _edge_added(self, eid):
        e = self.project.edges[eid]
        if eid in self.edge_items:
            return
        src, dst = self.node_items.get(e.src), self.node_items.get(e.dst)
        if not (src and dst):
            return
        item = EdgeItem(self, eid, src, dst)
        src.edges.add(item)
        dst.edges.add(item)
        self.addItem(item)
        self.edge_items[eid] = item

    def _edge_changed(self, eid):
        item = self.edge_items.get(eid)
        e = self.project.edges.get(eid)
        if not (item and e):
            return
        if item.src.node_id != e.src or item.dst.node_id != e.dst:   # reversed
            item.src.edges.discard(item)
            item.dst.edges.discard(item)
            item.src, item.dst = self.node_items[e.src], self.node_items[e.dst]
            item.src.edges.add(item)
            item.dst.edges.add(item)
        if item.zValue() != e.z:
            item.setZValue(e.z)
            self.schedule_reroute()                 # gaps depend on what's in front
        item.update_path()

    def _edge_removed(self, eid):
        item = self.edge_items.pop(eid, None)
        if item:
            item.src.edges.discard(item)
            item.dst.edges.discard(item)
            self.removeItem(item)

    def _refresh_all(self):
        for item in self.node_items.values():
            item.update()
        for item in self.edge_items.values():
            item.update_path()

    # ------------------------------------------------- board grows forever
    def schedule_rect_update(self):
        self._rect_timer.start()

    def update_scene_rect(self):
        """Keep plenty of empty board around the content so you can always
        scroll further and keep building.  Only ever grows during a session."""
        content = self.itemsBoundingRect() | QRectF(-1000, -700, 2000, 1400)
        self.setSceneRect(self.sceneRect() | content.adjusted(-2000, -1500, 2000, 1500))

    def content_rect(self) -> QRectF:
        r = QRectF()
        for item in list(self.node_items.values()) + list(self.edge_items.values()):
            r |= item.sceneBoundingRect()
        return r.adjusted(-20, -20, 20, 20) if not r.isNull() else QRectF(0, 0, 400, 300)

    def drawBackground(self, p: QPainter, rect: QRectF):
        if self.exporting:
            p.fillRect(rect, QColor("white"))
            return
        p.fillRect(rect, BG)
        views = self.views()
        zoom = views[0].transform().m11() if views else 1.0
        spacing = DOT_SPACING
        while spacing * zoom < 9:
            spacing *= 2
        left = math.floor(rect.left() / spacing) * spacing
        top = math.floor(rect.top() / spacing) * spacing
        pts = [QPointF(x, y)
               for x in _frange(left, rect.right(), spacing)
               for y in _frange(top, rect.bottom(), spacing)]
        pen = QPen(DOT, 2.2)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawPoints(QPolygonF(pts))

    # ------------------------------------------------------------ selection
    def _track_selection(self):
        current = []
        for item in self.selectedItems():
            if isinstance(item, NodeItem):
                current.append(("n", item.node_id))
            elif isinstance(item, EdgeItem):
                current.append(("e", item.edge_id))
        cur = set(current)
        self.sel_order = [k for k in self.sel_order if k in cur] + \
                         [k for k in current if k not in self.sel_order]

    def selected_node_ids(self) -> list[int]:
        return [i for k, i in self.sel_order if k == "n" and i in self.node_items]

    def selected_edge_ids(self) -> list[int]:
        return [i for k, i in self.sel_order if k == "e" and i in self.edge_items]

    def item_color(self, it) -> str:
        if isinstance(it, NodeItem):
            return self.project.nodes[it.node_id].color.upper()
        return self.project.edges[it.edge_id].color.upper()

    def all_items(self):
        return list(self.node_items.values()) + list(self.edge_items.values())

    def select_where(self, pred, mode="replace"):
        """Select items matching pred.  mode: replace / narrow (keep only
        matching ones of the current selection) / add."""
        current = set(self.selectedItems())
        for it in self.all_items():
            match = bool(pred(it))
            want = (match if mode == "replace" else
                    match and it in current if mode == "narrow" else match or it in current)
            if it.isSelected() != want:
                it.setSelected(want)
        n, m = len(self.selected_node_ids()), len(self.selected_edge_ids())
        self.message.emit(f"Selected {n} box(es)/note(s) and {m} arrow(s).")

    def invert_selection(self):
        for it in self.all_items():
            it.setSelected(not it.isSelected())

    def select_linked(self, nid):
        """The box plus every box and arrow connected to it, any distance away."""
        out: dict = {}
        for e in self.project.edges.values():
            out.setdefault(e.src, []).append(e.dst)
            out.setdefault(e.dst, []).append(e.src)
        seen, stack = set(), [nid]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(out.get(n, []))
        edges = [e.id for e in self.project.edges.values() if e.src in seen and e.dst in seen]
        self.select_ids(seen, edges)

    def select_ids(self, node_ids=(), edge_ids=()):
        self.clearSelection()
        for i in node_ids:
            if i in self.node_items:
                self.node_items[i].setSelected(True)
        for i in edge_ids:
            if i in self.edge_items:
                self.edge_items[i].setSelected(True)

    # ------------------------------------------------------------ stacking
    @staticmethod
    def footprint(it) -> QPainterPath:
        """The area an item covers, in scene coordinates (a boundary covers
        its whole inside, not just the border you can grab)."""
        if isinstance(it, FrameItem):
            return it.mapToScene(it.outline_path())
        return it.mapToScene(it.shape())

    def arrange(self, how: str):
        """Restack the selection.  how: "front" / "back" (all the way), or
        "forward" / "backward" (one step: past the next thing it overlaps)."""
        sel = [it for it in self.selectedItems() if isinstance(it, (NodeItem, EdgeItem))]
        if not sel:
            return
        if how in ("front", "back"):
            self.project.bring_to_front([it.node_id for it in sel if isinstance(it, NodeItem)],
                                        front=how == "front",
                                        edge_ids=[it.edge_id for it in sel if isinstance(it, EdgeItem)])
            return
        up = how == "forward"
        others = [it for it in list(self.node_items.values()) + list(self.edge_items.values())
                  if not it.isSelected()]
        nz, ez = {}, {}
        for it in sorted(sel, key=lambda i: i.zValue(), reverse=up):
            z, area = it.zValue(), self.footprint(it)
            past = [o.zValue() for o in others
                    if (o.zValue() > z if up else o.zValue() < z) and area.intersects(self.footprint(o))]
            if not past:
                continue
            new = min(past) + 0.5 if up else max(past) - 0.5
            if isinstance(it, NodeItem):
                nz[it.node_id] = new
            else:
                ez[it.edge_id] = new
        if nz or ez:
            self.project.set_layers(nz, ez)
        else:
            self.message.emit("Nothing overlapping it to move "
                              + ("in front of." if up else "behind."))

    # ------------------------------------------------- picking overlapping
    def items_under(self, sp: QPointF) -> list:
        """Everything at a point, front to back, including a boundary whose
        inside the point is in.  For choosing between overlapping things."""
        out = [it for it in self.items(sp) if isinstance(it, (NodeItem, EdgeItem))]
        for it in self.node_items.values():
            if isinstance(it, FrameItem) and it not in out and self.footprint(it).contains(sp):
                out.append(it)
        out.sort(key=lambda i: -i.zValue())
        return out

    def describe(self, it) -> str:
        """A short label for an item, e.g. "Box: Order lights"."""
        def short(t):
            t = " ".join((t or "").split())
            return (t[:38] + "…") if len(t) > 40 else t
        if isinstance(it, EdgeItem):
            e = it.edge
            return (f"Arrow: {short(self.project.nodes[e.src].text) or '(box)'} → "
                    f"{short(self.project.nodes[e.dst].text) or '(box)'}")
        n = self.project.nodes[it.node_id]
        kind = {"note": "Note", "frame": "Boundary"}.get(n.kind, "Box")
        return f"{kind}: {short(n.text) or '(no text)'}"

    def peek(self, it):
        """Outline one item (while hovering it in a pick list); None clears."""
        if self._peek is not None:
            self.removeItem(self._peek)
            self._peek = None
        if it is None or it.scene() is not self:
            return
        pk = QGraphicsPathItem(self.footprint(it))
        pen = QPen(SELECT, 3, Qt.DashLine)
        pen.setCosmetic(True)
        pk.setPen(pen)
        pk.setBrush(QColor(37, 99, 235, 45))
        pk.setZValue(1e12)
        pk.setAcceptedMouseButtons(Qt.NoButton)
        self.addItem(pk)
        self._peek = pk

    # ----------------------------------------------------- connecting boxes
    def set_connect_mode(self, on: bool):
        if on == self.connect_mode:
            return
        self.connect_mode = on
        self._cancel_connect()
        for v in self.views():
            v.update_cursor()
        self.connect_mode_changed.emit(on)
        self.message.emit("Arrow tool: drag from one box to another. Esc or A to finish." if on else "")

    def _cancel_connect(self):
        if self._temp_line:
            self.removeItem(self._temp_line)
        self._temp_line = None
        self._connect_src = None

    def node_item_at(self, pos: QPointF) -> NodeItem | None:
        for item in self.items(pos):
            while item and not isinstance(item, NodeItem):
                item = item.parentItem()
            if item and not isinstance(item, FrameItem):    # arrows don't attach to boundaries
                return item
        return None

    @staticmethod
    def _shift_adds(e):
        """Shift+click adds to / removes from the selection, the same as Ctrl+click."""
        if e.modifiers() & Qt.ShiftModifier:
            e.setModifiers(e.modifiers() | Qt.ControlModifier)

    def mousePressEvent(self, e):
        self._shift_adds(e)
        if self.connect_mode and e.button() == Qt.LeftButton:
            src = self.node_item_at(e.scenePos())
            if src:
                self._connect_src = src
                c = src.scene_rect().center()
                self._temp_line = self.addLine(QLineF(c, e.scenePos()),
                                               QPen(SELECT, 2, Qt.DashLine))
                self._temp_line.setZValue(10_000_000)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self._shift_adds(e)
        if self._connect_src and self._temp_line:
            line = self._temp_line.line()
            line.setP2(e.scenePos())
            self._temp_line.setLine(line)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._shift_adds(e)
        if self._connect_src:
            src = self._connect_src
            dst = self.node_item_at(e.scenePos())
            self._cancel_connect()
            if dst and dst is not src:
                if not self.project.add_edge(src.node_id, dst.node_id):
                    self.message.emit("Those boxes are already linked that way.")
            e.accept()
            return
        super().mouseReleaseEvent(e)
        self.commit_moves()

    def mouseDoubleClickEvent(self, e):
        if not self.connect_mode and not self.itemAt(e.scenePos(), self._view_transform()):
            self.add_node("box", "M", e.scenePos())
            return
        super().mouseDoubleClickEvent(e)

    def _view_transform(self):
        v = self.views()
        return v[0].transform() if v else None

    def commit_moves(self):
        """Write dragged positions back to the model (one undo step)."""
        changes = {}
        for nid, item in self.node_items.items():
            n = self.project.nodes.get(nid)
            if n and (abs(item.x() - n.x) > 0.01 or abs(item.y() - n.y) > 0.01):
                changes[nid] = {"x": item.x(), "y": item.y()}
        self.move_nodes(changes)

    def move_nodes(self, changes: dict, coalesce=None):
        """Apply {node_id: {"x":, "y":}} as one undo step.  Hand-routed arrows
        whose two boxes both move by the same amount keep their shape."""
        if changes:
            with self.project.batch():
                for e in list(self.project.edges.values()):
                    if e.points and e.src in changes and e.dst in changes:
                        a, b = self.project.nodes[e.src], self.project.nodes[e.dst]
                        da = (changes[e.src]["x"] - a.x, changes[e.src]["y"] - a.y)
                        db = (changes[e.dst]["x"] - b.x, changes[e.dst]["y"] - b.y)
                        if abs(da[0] - db[0]) < 0.01 and abs(da[1] - db[1]) < 0.01:
                            self.project.update_edge(e.id, points=[[x + da[0], y + da[1]]
                                                                   for x, y in e.points])
                self.project.update_many(changes, coalesce)

    # ------------------------------------------------------------ editing
    def start_text_edit(self, item: NodeItem):
        if self._editor:
            self.finish_text_edit(force=True)     # close the previous editor properly first
        self.clearSelection()
        item.setSelected(True)
        item.editing = True
        item.update()
        self._editor = InlineEditor(self, item)
        self._editor.setFocus(Qt.MouseFocusReason)
        cur = self._editor.textCursor()
        cur.select(cur.SelectionType.Document)
        self._editor.setTextCursor(cur)

    def finish_text_edit(self, force=False):
        ed = self._editor
        if ed is None or (ed.hasFocus() and not force):
            return
        self._editor = None
        target = ed.target
        text = ed.toPlainText()
        try:
            target.editing = False
            ed.setParentItem(None)
            self.removeItem(ed)
            target.update()
        except RuntimeError:       # target was deleted while editing
            return
        self.project.update_node(target.node_id, text=text)
        for v in self.views():
            v.setFocus()

    def is_editing_text(self) -> bool:
        return self._editor is not None

    def board_nodes(self):
        """Nodes drawn on the flowchart (not Gantt-only tasks)."""
        return [n for n in self.project.nodes.values() if n.on_flow]

    def place_on_board(self, node_ids) -> int:
        """Lay out Gantt-only tasks as boxes below what's already on the board,
        in dependency order, coloured by their Gantt section."""
        from .layout import layered_layout
        p = self.project
        ids = [i for i in node_ids if i in p.nodes and not p.nodes[i].on_flow]
        if not ids:
            return 0
        if self.node_items:
            r = self.content_rect()
            origin = (r.left() + 20, r.bottom() + 160)
        else:
            origin = (0, 0)
        rows, _ = p.task_order()
        rank = {nid: k for k, nid in enumerate(rows)}
        sec_rank = {s.id: k for k, s in enumerate(p.ordered_sections())}

        def key(i):
            n = p.nodes[i]
            return (sec_rank.get(n.section, -1), rank.get(i, 1e9), i)
        arrows = [(e.src, e.dst) for e in p.edges.values()]
        pos = layered_layout(ids, arrows, key, origin)
        colors = {}
        for i in ids:
            n = p.nodes[i]
            if n.color.upper() == "#FFFFFF" and n.section in p.sections:
                c = QColor(p.sections[n.section].color)
                colors[i] = c.lighter(200 if c.lightness() < 110 else 175).name().upper()
        p.set_on_flow(pos, colors)
        self.select_ids(ids)
        return len(ids)

    # ------------------------------------------------- keyboard commands
    def _free_spot(self, x, y, w, h):
        """Shift (x, y) until a w*h box there doesn't sit exactly on another."""
        for _ in range(50):
            if not any(abs(n.x - x) < 5 and abs(n.y - y) < 5
                       for n in self.board_nodes() if n.kind != "frame"):
                return x, y
            x, y = x + 30, y + 30
        return x, y

    def add_node(self, kind="box", size="M", at: QPointF | None = None, edit=True):
        if at is None:
            at = self.views()[0].insert_point() if self.views() else QPointF(0, 0)
        w, h = (180, 120) if kind == "note" else BOX_SIZES[size]
        x, y = self._free_spot(snap(at.x() - w / 2), snap(at.y() - h / 2), w, h)
        node = self.project.add_node(kind, x, y, size)
        item = self.node_items[node.id]
        self.select_ids([node.id])
        if edit:
            self.start_text_edit(item)
        return node

    def add_child(self, direction="down"):
        """New box below (or right of) the selected box, already linked."""
        ids = self.selected_node_ids()
        if not ids:
            self.message.emit("Select a box first.")
            return
        self.extend_from(ids[-1], "bottom" if direction == "down" else "right", force_new=True)

    # ---------------------------------------------- grow the flow from a side
    def nearby_box(self, nid: int, side: str):
        """The closest box just beyond `side` of box nid (lined up with it and
        no more than NEAR away), or None."""
        a = self.project.nodes[nid]
        best = None
        for n in self.board_nodes():
            if n.id == nid or n.kind != "box":
                continue
            if side in ("top", "bottom"):
                overlap = min(a.x + a.w, n.x + n.w) - max(a.x, n.x)
                gap = n.y - (a.y + a.h) if side == "bottom" else a.y - (n.y + n.h)
            else:
                overlap = min(a.y + a.h, n.y + n.h) - max(a.y, n.y)
                gap = n.x - (a.x + a.w) if side == "right" else a.x - (n.x + n.w)
            if overlap > 0 and -5 <= gap <= NEAR and (best is None or gap < best[0]):
                best = (gap, n)
        return best[1] if best else None

    def _space_taken(self, x, y, w, h, margin=10) -> bool:
        return any(x < n.x + n.w + margin and n.x < x + w + margin and
                   y < n.y + n.h + margin and n.y < y + h + margin
                   for n in self.board_nodes() if n.kind != "frame")

    def extend_from(self, nid: int, side: str, force_new=False):
        """Clicked the "+" on a side of a box (or Ctrl+arrow key).

        If a box already sits just beyond that side, link to it (arrow from
        the clicked box).  Otherwise make a new box the same size, a short gap
        away, link to it and start typing in it.  force_new skips the search.
        """
        parent = self.project.nodes.get(nid)
        if parent is None:
            return None
        if not force_new:
            near = self.nearby_box(nid, side)
            if near:
                if self.project.add_edge(nid, near.id):
                    self.message.emit("Linked to the nearby box.")
                else:
                    self.message.emit("Already linked to the nearby box. "
                                      "Shift+click the + to add another box.")
                self.select_ids([near.id])
                return near
        w, h = parent.w, parent.h
        dx, dy = SIDES[side]
        if dy:
            x, y = parent.x, parent.y + (parent.h + GAP_V if dy > 0 else -(h + GAP_V))
            step = (w + 40, 0)      # if taken, slide sideways along the row
        else:
            x, y = parent.x + (parent.w + GAP_H if dx > 0 else -(w + GAP_H)), parent.y
            step = (0, h + 40)      # if taken, slide down the column
        for _ in range(60):
            if not self._space_taken(x, y, w, h):
                break
            x, y = x + step[0], y + step[1]
        if self.project.settings.snap:
            x, y = snap(x), snap(y)
        with self.project.batch():
            node = self.project.add_node("box", x, y, w=w, h=h, font_size=parent.font_size)
            self.project.add_edge(nid, node.id)
        self.select_ids([node.id])
        self.start_text_edit(self.node_items[node.id])
        return node

    def link_selected(self):
        ids = self.selected_node_ids()
        if len(ids) < 2:
            self.message.emit("Select two or more boxes (in order) to link them.")
            return
        with self.project.batch():
            made = sum(1 for a, b in zip(ids, ids[1:]) if self.project.add_edge(a, b))
        self.message.emit(f"Added {made} arrow(s).")

    def delete_selected(self):
        self.project.delete(self.selected_node_ids(), self.selected_edge_ids())

    def duplicate_selected(self):
        ids = self.selected_node_ids()
        if not ids:
            return
        mapping = {}
        with self.project.batch():
            for nid in ids:
                n = self.project.nodes[nid]
                copy = self.project.add_node(n.kind, n.x + 30, n.y + 30, w=n.w, h=n.h,
                                             text=n.text, color=n.color, font_size=n.font_size,
                                             in_gantt=n.in_gantt, duration=n.duration,
                                             people=list(n.people), line=n.line,
                                             outline=[list(q) for q in n.outline],
                                             priority=n.priority, labels=list(n.labels),
                                             notes=n.notes, sprint=n.sprint,
                                             checklist=[[t, False] for t, _ in n.checklist])
                mapping[nid] = copy.id
            for e in list(self.project.edges.values()):
                if e.src in mapping and e.dst in mapping:
                    self.project.add_edge(mapping[e.src], mapping[e.dst], label=e.label,
                                          color=e.color, style=e.style, dependency=e.dependency)
        self.select_ids(mapping.values())

    def set_color(self, color: str):
        nodes, edges = self.selected_node_ids(), self.selected_edge_ids()
        if not nodes and not edges:
            self.message.emit("Select boxes, notes or arrows to colour.")
            return
        with self.project.batch():
            self.project.update_many({i: {"color": color} for i in nodes})
            for i in edges:
                self.project.update_edge(i, color=color if color.upper() != "#FFFFFF" else "#78889A")

    def set_size(self, key: str):
        w, h = BOX_SIZES[key]
        self.project.update_many({i: {"w": w, "h": h} for i in self.selected_node_ids()
                                  if self.project.nodes[i].kind != "frame"})

    def nudge(self, dx, dy):
        ids = set(self.selected_node_ids())
        for i in list(ids):                      # boundaries carry their contents
            item = self.node_items.get(i)
            if isinstance(item, FrameItem):
                ids |= {m.node_id for m in item.members()}
        self.move_nodes({i: {"x": self.project.nodes[i].x + dx, "y": self.project.nodes[i].y + dy}
                         for i in ids}, coalesce="nudge")

    # --------------------------------------------------------- boundaries
    FRAME_PAD = 30

    def add_frame(self, at: QPointF | None = None):
        """A boundary around the selected boxes/notes, or an empty one at the
        mouse.  Starts with its title ready to type."""
        ids = [i for i in self.selected_node_ids() if i in self.node_items]
        pad = self.FRAME_PAD
        if ids:
            r = QRectF()
            for i in ids:
                r |= self.node_items[i].scene_rect()
            x, y = snap(r.left() - pad), snap(r.top() - pad - FRAME_TITLE_H)
            w, h = snap(r.width() + 2 * pad) + GRID, snap(r.height() + 2 * pad + FRAME_TITLE_H) + GRID
        else:
            if at is None:
                at = self.views()[0].insert_point() if self.views() else QPointF(0, 0)
            w, h = 480, 320
            x, y = snap(at.x() - w / 2), snap(at.y() - h / 2)
        node = self.project.add_node("frame", x, y, w=w, h=h, text="Sub-section", font_size=11)
        self.select_ids([node.id])
        self.start_text_edit(self.node_items[node.id])
        return node

    def reset_frame_outline(self, frame_id: int):
        """Back to a plain rectangle around the current shape."""
        if frame_id in self.project.nodes:
            self.project.update_node(frame_id, outline=[])

    def frame_contents(self, frame_id: int) -> list[int]:
        item = self.node_items.get(frame_id)
        return [m.node_id for m in item.members()] if isinstance(item, FrameItem) else []

    def section_from_frame(self, frame_id: int) -> int:
        """Turn a boundary into a Gantt section holding the tasks inside it."""
        from .model import strong_color
        n = self.project.nodes[frame_id]
        tasks = [i for i in self.frame_contents(frame_id) if self.project.nodes[i].is_task]
        name = " ".join(n.text.split()) or "Sub-section"
        self.project.add_section(name[:60], strong_color(n.color), node_ids=tasks)
        self.message.emit(f"Made Gantt section “{name}” with {len(tasks)} task(s).")
        return len(tasks)


def _dot(*colors):
    """Small menu icon: one or two coloured dots."""
    from PySide6.QtGui import QIcon, QPixmap
    pm = QPixmap(2 + 13 * len(colors), 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    for k, c in enumerate(colors):
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QRectF(1 + k * 13, 1, 12, 12))
    p.end()
    return QIcon(pm)


def _swatch(color: str):
    from .panels import swatch_icon
    return swatch_icon(color)


def _frange(start, stop, step):
    v = start
    while v <= stop:
        yield v
        v += step


# ============================================================================
class SelectionFilter:
    """What a drag-selection (and Select all) is allowed to pick up."""

    def __init__(self):
        self.boxes = self.notes = self.arrows = self.frames = True
        self.color: str | None = None     # only this fill/line colour
        self.inside = False               # only items wholly inside the box

    def is_default(self) -> bool:
        return (self.boxes and self.notes and self.arrows and self.frames
                and not self.color and not self.inside)

    def accepts(self, project, item) -> bool:
        if isinstance(item, NodeItem):
            n = project.nodes.get(item.node_id)
            allowed = {"box": self.boxes, "note": self.notes, "frame": self.frames}.get(n.kind if n else "", False)
            if n is None or not allowed:
                return False
            return not self.color or n.color.upper() == self.color
        if isinstance(item, EdgeItem):
            e = project.edges.get(item.edge_id)
            if e is None or not self.arrows:
                return False
            return not self.color or e.color.upper() == self.color
        return False


class FilterBar(QFrame):
    """Small bar at the top-left of the board: what drag-selection picks up."""

    def __init__(self, view: "FlowView"):
        super().__init__(view)
        self.view = view
        self.setObjectName("filterBar")
        self.setStyleSheet("#filterBar { background: rgba(255,255,255,235); border: 1px solid #CBD5E1;"
                           " border-radius: 6px; } QToolButton { padding: 2px 6px; }"
                           " QToolButton:checked { background: #DBEAFE; border: 1px solid #93C5FD;"
                           " border-radius: 4px; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 8, 3)
        lay.setSpacing(4)
        lab = QLabel("Select:")
        lab.setToolTip("What dragging a box on the empty board selects.\n"
                       "Shift+drag adds to the selection, Alt+drag removes from it.\n"
                       "Right-click a selection to narrow it down further.")
        lay.addWidget(lab)
        self.btn = {}
        for key, text in [("boxes", "Boxes"), ("notes", "Notes"), ("arrows", "Arrows"),
                          ("frames", "Boundaries")]:
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setChecked(True)
            b.toggled.connect(lambda on, k=key: self._set(k, on))
            lay.addWidget(b)
            self.btn[key] = b
        self.color = QComboBox()
        self.color.setToolTip("Only pick up items of this colour")
        self.color.activated.connect(self._color_chosen)
        lay.addWidget(self.color)
        self.inside = QCheckBox("Wholly inside")
        self.inside.setToolTip("Only items completely inside the selection box\n"
                               "(otherwise anything it touches)")
        self.inside.toggled.connect(lambda on: self._set("inside", on))
        lay.addWidget(self.inside)
        self.refresh_colors()
        self.adjustSize()

    def _set(self, key, value):
        setattr(self.view.filter, key, value)

    def _color_chosen(self, _i):
        self.view.filter.color = self.color.currentData()

    def refresh_colors(self):
        """List the colours actually used on the board."""
        from .panels import swatch_icon
        p = self.view.flow.project
        used = sorted({n.color.upper() for n in p.nodes.values() if n.on_flow} |
                      {e.color.upper() for e in p.edges.values()})
        current = self.view.filter.color
        self.color.blockSignals(True)
        self.color.clear()
        self.color.addItem("Any colour", None)
        for c in used:
            self.color.addItem(swatch_icon(c), c, c)
        idx = self.color.findData(current)
        self.color.setCurrentIndex(max(0, idx))
        if idx < 0:
            self.view.filter.color = None
        self.color.blockSignals(False)
        self.adjustSize()

    def showEvent(self, e):
        self.refresh_colors()
        super().showEvent(e)

    def mousePressEvent(self, e):
        self.refresh_colors()
        super().mousePressEvent(e)


# ============================================================================
class FlowView(QGraphicsView):
    zoom_changed = Signal(float)
    MIN_ZOOM, MAX_ZOOM = 0.05, 4.0
    ZOOM_STEP = 0.05          # zoom buttons / Ctrl+= / Ctrl+- move 5 percentage points

    def __init__(self, scene: FlowScene):
        super().__init__(scene)
        self.flow = scene
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing |
                            QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.NoDrag)      # drag-selection is our own (with filters)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self._pan_from = None
        self._space = False
        self._cursor = None
        self._band = None            # drag-selection in progress
        self.filter = SelectionFilter()
        self.filter_bar = FilterBar(self)
        self.filter_bar.move(8, 8)
        scene.project.changed.connect(self.filter_bar.refresh_colors)
        # key for the connection highlight, bottom-left of the board
        self.hl_legend = QLabel(self)
        self.hl_legend.setStyleSheet("background: rgba(255,255,255,235); border: 1px solid #CBD5E1;"
                                     " border-radius: 6px; padding: 4px 8px; color: #374151;")
        self.hl_legend.hide()
        scene.highlight_changed.connect(self._update_legend)

    # -------------------------------------------------------------- zoom
    def zoom(self) -> float:
        return self.transform().m11()

    def set_zoom(self, z: float, anchor_mouse=False):
        z = max(self.MIN_ZOOM, min(self.MAX_ZOOM, z))
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse if anchor_mouse
                                     else QGraphicsView.AnchorViewCenter)
        self.scale(z / self.zoom(), z / self.zoom())
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.zoom_changed.emit(self.zoom())

    def _stepped(self, direction: int) -> float:
        """Next 5% mark up or down (e.g. 87% -> 90% or 85%)."""
        pct = round(self.zoom() * 100, 3)     # 99.9999999 is really 100
        step = self.ZOOM_STEP * 100
        if direction > 0:
            nxt = (int(pct // step) + 1) * step
        else:
            nxt = (int(-(-pct // step)) - 1) * step     # ceil, then one step down
        return nxt / 100

    def zoom_in(self):
        self.set_zoom(self._stepped(1))

    def zoom_out(self):
        self.set_zoom(self._stepped(-1))

    def zoom_actual(self):
        self.set_zoom(1.0)

    def zoom_fit(self):
        if not self.flow.node_items:
            self.set_zoom(1.0)
            self.centerOn(0, 0)
            return
        r = self.flow.content_rect().adjusted(-40, -40, 40, 40)
        vp = self.viewport().rect()
        z = min(vp.width() / r.width(), vp.height() / r.height(), 1.5)
        self.set_zoom(z)
        self.centerOn(r.center())

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom() * (1.0015 ** e.angleDelta().y()), anchor_mouse=True)
            e.accept()
            return
        if e.modifiers() & Qt.ShiftModifier:   # Shift + wheel scrolls sideways
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - e.angleDelta().y())
            e.accept()
            return
        super().wheelEvent(e)

    # -------------------------------------------------------------- pan
    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton or (self._space and e.button() == Qt.LeftButton):
            self._pan_from = e.position()
            self.set_cursor_shape(Qt.ClosedHandCursor)
            e.accept()
            return
        # Alt+click: choose from everything under the cursor (as in KiCad).
        # Alt+drag on empty board still removes from the selection.
        if (e.button() == Qt.LeftButton and e.modifiers() & Qt.AltModifier
                and not self.flow.connect_mode):
            sp = self.mapToScene(e.position().toPoint())
            direct = [it for it in self.flow.items(sp) if isinstance(it, (NodeItem, EdgeItem))]
            if direct or len(self.flow.items_under(sp)) > 1:
                self.pick_menu(sp, e.globalPosition().toPoint(),
                               add=bool(e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)))
                e.accept()
                return
        keep = list(self.flow.selectedItems())
        super().mousePressEvent(e)
        # Pressed on empty board: start a drag-selection box.
        #   plain drag  replace the selection
        #   Shift/Ctrl  add to it          Alt  remove from it
        if (e.button() == Qt.LeftButton and not self.flow.connect_mode
                and self.flow.mouseGrabberItem() is None and not self.flow.is_editing_text()):
            mods = e.modifiers()
            op = ("remove" if mods & Qt.AltModifier else
                  "add" if mods & (Qt.ShiftModifier | Qt.ControlModifier) else "replace")
            if op != "replace":                 # the scene cleared it on the click; put it back
                for it in keep:
                    try:
                        it.setSelected(True)
                    except RuntimeError:
                        pass
            self._band = {"origin": e.position().toPoint(), "op": op,
                          "base": set(self.flow.selectedItems()), "widget": None}

    def mouseMoveEvent(self, e):
        if self._pan_from is not None:
            d = e.position() - self._pan_from
            self._pan_from = e.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            e.accept()
            return
        if self._band is not None:
            self._update_band(e.position().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)
        if not e.buttons():
            self.update_cursor(e.position())

    # ---------------------------------------------------- drag-selection
    def _update_band(self, pos):
        b = self._band
        rect = QRect(b["origin"], pos).normalized()
        if b["widget"] is None:
            if (pos - b["origin"]).manhattanLength() < 4:
                return
            b["widget"] = QRubberBand(QRubberBand.Rectangle, self.viewport())
            b["widget"].show()
        b["widget"].setGeometry(rect)
        area = self.mapToScene(rect).boundingRect()
        picked = self.items_in(area)
        base = b["base"]
        if b["op"] == "replace":
            want = picked
        elif b["op"] == "add":
            want = base | picked
        else:
            want = base - picked
        for it in list(self.flow.node_items.values()) + list(self.flow.edge_items.values()):
            sel = it in want
            if it.isSelected() != sel:
                it.setSelected(sel)

    def items_in(self, area: QRectF) -> set:
        """Items the selection box takes, after the filter bar's choices."""
        f = self.filter
        mode = Qt.ContainsItemShape if f.inside else Qt.IntersectsItemShape
        out = set()
        for it in self.flow.items(area, mode):
            if isinstance(it, FrameItem) and not area.contains(it.scene_rect()):
                continue            # a boundary is only picked up when wholly inside the box
            if isinstance(it, (NodeItem, EdgeItem)) and f.accepts(self.flow.project, it):
                out.add(it)
        return out

    # ------------------------------------------------ right-click selection
    def fill_pick_menu(self, m: QMenu, items, add=False):
        """List items in a menu; hovering one outlines it on the board,
        choosing it selects it."""
        S = self.flow
        acts = {}
        for it in items:
            a = m.addAction(_swatch(S.item_color(it)), S.describe(it))
            a.setCheckable(True)
            a.setChecked(it.isSelected())
            acts[a] = it

        def choose(a):
            it = acts.get(a)
            if it is None or it.scene() is not S:
                return
            if add:
                it.setSelected(not it.isSelected())
            else:
                S.clearSelection()
                it.setSelected(True)
        m.hovered.connect(lambda a: S.peek(acts.get(a)))
        m.aboutToHide.connect(lambda: S.peek(None))
        m.triggered.connect(choose)
        return acts

    def pick_menu(self, sp: QPointF, global_pos, add=False):
        """Pop up a list of everything under the cursor to select from."""
        items = self.flow.items_under(sp)
        if not items:
            return
        m = QMenu(self)
        m.addSection("Select (front to back)")
        self.fill_pick_menu(m, items, add)
        m.exec(global_pos)

    def contextMenuEvent(self, e):
        if self.flow.connect_mode:
            return
        S, p = self.flow, self.flow.project
        sp = self.mapToScene(e.pos())
        under = S.items_under(sp)
        hit = next((it for it in S.items(sp) if isinstance(it, (NodeItem, EdgeItem))), None)
        if hit is not None and not hit.isSelected():
            S.clearSelection()
            hit.setSelected(True)
        sel = [it for it in S.selectedItems() if isinstance(it, (NodeItem, EdgeItem))]
        m = QMenu(self)
        if len(under) > 1:                     # overlapping things: pick one (Alt+click)
            self.fill_pick_menu(m.addMenu("Select under cursor\tAlt+click"), under)

        def node(it):
            return p.nodes.get(it.node_id) if isinstance(it, NodeItem) else None

        def kind_is(k):
            return lambda it: (isinstance(it, EdgeItem) if k == "arrow"
                               else isinstance(it, NodeItem) and node(it) and node(it).kind == k)

        if sel:
            narrow = m.addMenu("Narrow selection to")
            for label, k in [("Boxes", "box"), ("Notes", "note"), ("Arrows", "arrow")]:
                narrow.addAction(label, lambda k=k: S.select_where(kind_is(k), "narrow"))
            colours = sorted({(node(it).color if node(it) else it.edge.color).upper() for it in sel})
            if len(colours) > 1:
                narrow.addSeparator()
                for c in colours:
                    narrow.addAction(_swatch(c), f"Colour {c}",
                                     lambda c=c: S.select_where(lambda it: S.item_color(it) == c, "narrow"))
            secs = {node(it).section for it in sel if node(it) and node(it).section in p.sections}
            if secs:
                narrow.addSeparator()
                for sid in secs:
                    narrow.addAction(f"Section: {p.sections[sid].name}",
                                     lambda sid=sid: S.select_where(
                                         lambda it: node(it) is not None and node(it).section == sid, "narrow"))
            people = {pid for it in sel if node(it) for pid in node(it).people}
            if people:
                narrow.addSeparator()
                for pid in sorted(people, key=lambda i: p.people[i].name):
                    narrow.addAction(f"Assigned to {p.people[pid].name}",
                                     lambda pid=pid: S.select_where(
                                         lambda it: node(it) is not None and pid in node(it).people, "narrow"))
            narrow.addSeparator()
            narrow.addAction("Late (will miss due date)", lambda: S.select_where(
                lambda it: node(it) is not None and (p.slack(it.node_id) or 0) < 0, "narrow"))
            narrow.addAction("Unscheduled", lambda: S.select_where(
                lambda it: node(it) is not None and node(it).is_task and not node(it).start, "narrow"))

        similar = m.addMenu("Select all similar" if hit is not None else "Select")
        if hit is not None:
            c = S.item_color(hit)
            similar.addAction(_swatch(c), "Same colour", lambda: S.select_where(
                lambda it: S.item_color(it) == c and type(it) is type(hit), "replace"))
            hn = node(hit)
            if hn and hn.section in p.sections:
                similar.addAction(f"Same section ({p.sections[hn.section].name})", lambda: S.select_where(
                    lambda it: node(it) is not None and node(it).section == hn.section, "replace"))
            if hn and hn.people:
                similar.addAction("Same people", lambda: S.select_where(
                    lambda it: node(it) is not None and set(node(it).people) & set(hn.people), "replace"))
            similar.addSeparator()
        similar.addAction("All boxes", lambda: S.select_where(kind_is("box"), "replace"))
        similar.addAction("All notes", lambda: S.select_where(kind_is("note"), "replace"))
        similar.addAction("All arrows", lambda: S.select_where(kind_is("arrow"), "replace"))
        if hit is not None and isinstance(hit, NodeItem):
            similar.addSeparator()
            similar.addAction("Everything linked to this box", lambda: S.select_linked(hit.node_id))
        if isinstance(hit, FrameItem):
            fid = hit.node_id
            m.addAction("Make a Gantt section from this boundary", lambda: S.section_from_frame(fid))
            hlf = m.addMenu("Highlight what's inside")
            hlf.addAction(_dot(HL_IN, HL_UP, HL_DOWN),
                          "Inside, plus what feeds in (orange) and what it leads to (green)",
                          lambda: S.highlight_frame(fid))
            hlf.addAction(_dot(HL_IN), "Inside only", lambda: S.highlight_frame(fid, links=False))
            m.addAction("Select everything inside", lambda: S.select_ids([fid] + S.frame_contents(fid)))
            m.addAction("Rename…", lambda: S.start_text_edit(hit))
            tp = m.addMenu("Title position")
            cur = p.nodes[fid].align
            for key, label in TITLE_ALIGN.items():
                act = tp.addAction(label, lambda key=key: p.update_many(
                    {i: {"align": key} for i in S.selected_node_ids() if p.nodes[i].kind == "frame"}
                    or {fid: {"align": key}}))
                act.setCheckable(True)
                act.setChecked(key == cur)
            if hit.custom():
                m.addAction("Reset outline to a rectangle", lambda: S.reset_frame_outline(fid))
            m.addSeparator()
        elif sel and any(isinstance(it, NodeItem) for it in sel):
            m.addAction("Draw a boundary around the selection\tCtrl+G", lambda: S.add_frame())
        if hit is not None and isinstance(hit, NodeItem) and not isinstance(hit, FrameItem):
            hl = m.addMenu("Highlight connections")
            nid = hit.node_id
            hl.addAction(_dot(HL_UP, HL_DOWN), "Both ways – upstream orange, downstream green",
                         lambda: S.highlight_connections(nid))
            hl.addAction(_dot(HL_DOWN), "Downstream – what this leads to",
                         lambda: S.highlight_connections(nid, up=False))
            hl.addAction(_dot(HL_UP), "Upstream – what leads to this",
                         lambda: S.highlight_connections(nid, down=False))
            hl.addSeparator()
            hl.addAction(_dot(HL_UP, HL_DOWN), "Direct links only (one arrow away)",
                         lambda: S.highlight_connections(nid, direct=True))
            hl.addAction(_dot(HL_UP, HL_DOWN), "Both ways, following loop / drawing-only arrows too",
                         lambda: S.highlight_connections(nid, loops=True))
        if S.highlight:
            m.addAction("Select the highlighted items", lambda: S.select_ids(*S.highlighted_ids()))
            m.addAction("Clear highlight\tEsc", S.clear_highlight)
        m.addSeparator()
        m.addAction("Invert selection", S.invert_selection)
        from . import clipboard                         # here: clipboard -> export -> gantt -> canvas
        if sel:
            m.addSeparator()
            m.addAction("Copy (also as a picture for Word / PowerPoint)\tCtrl+C",
                        lambda: S.message.emit(f"Copied {clipboard.copy_selection(S)} item(s)."))
        if clipboard.can_paste():
            if not sel:
                m.addSeparator()
            at = self.mapToScene(e.pos())
            m.addAction("Paste here\tCtrl+V",
                        lambda: S.message.emit(f"Pasted {len(clipboard.paste(S, at))} item(s)."))
        if sel:
            m.addSeparator()
            order = m.addMenu("Order")
            order.addAction("Bring to front\t]", lambda: S.arrange("front"))
            order.addAction("Bring forward\tCtrl+]", lambda: S.arrange("forward"))
            order.addAction("Send backward\tCtrl+[", lambda: S.arrange("backward"))
            order.addAction("Send to back\t[", lambda: S.arrange("back"))
            m.addAction("Link selected boxes in order\tL", S.link_selected)
            m.addAction("Duplicate\tCtrl+D", S.duplicate_selected)
            m.addAction("Delete\tDel", S.delete_selected)
        m.exec(e.globalPos())

    def _finish_band(self):
        b, self._band = self._band, None
        if b and b["widget"]:
            b["widget"].hide()
            b["widget"].deleteLater()
            n = len(self.flow.selected_node_ids())
            m = len(self.flow.selected_edge_ids())
            self.flow.message.emit(f"Selected {n} box(es)/note(s) and {m} arrow(s)."
                                   + ("" if self.filter.is_default() else "  (selection filter on)"))

    def set_cursor_shape(self, shape):
        """The only place the board's mouse pointer is changed.  Setting it
        only when it actually changes stops it flickering or disappearing."""
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)
        self._cursor = shape

    def update_cursor(self, pos=None):
        if pos is None:
            pos = self.viewport().mapFromGlobal(QCursor.pos())
        if self._pan_from is not None:
            self.set_cursor_shape(Qt.ClosedHandCursor)
            return
        if self._space:
            self.set_cursor_shape(Qt.OpenHandCursor)
            return
        if self.flow.connect_mode:
            self.set_cursor_shape(Qt.CrossCursor)
            return
        sp = self.mapToScene(pos.toPoint() if hasattr(pos, "toPoint") else pos)
        shape = Qt.ArrowCursor
        for item in self.flow.items(sp):
            if isinstance(item, InlineEditor):
                shape = Qt.IBeamCursor
                break
            if isinstance(item, NodeItem):
                shape = item.cursor_at(item.mapFromScene(sp))
                break
            if isinstance(item, EdgeItem):
                h = item.hit(sp)
                if h:
                    shape = (Qt.SizeAllCursor if h[0] == "bend" else
                             Qt.SizeVerCursor if h[2] == "h" else
                             Qt.SizeHorCursor if h[2] == "v" else Qt.SizeAllCursor)
                break
        self.set_cursor_shape(shape)

    def mouseReleaseEvent(self, e):
        if self._pan_from is not None:
            self._pan_from = None
            self.update_cursor(e.position())
            e.accept()
            return
        if self._band is not None:
            self._finish_band()
            e.accept()
            return
        super().mouseReleaseEvent(e)
        self.update_cursor(e.position())

    def keyPressEvent(self, e):
        if self.flow.is_editing_text():
            super().keyPressEvent(e)
            return
        k, mods = e.key(), e.modifiers()
        step = 1 if mods & Qt.ShiftModifier else GRID
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0),
                 Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if k == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.update_cursor()
            return
        if k in moves and (mods & Qt.ControlModifier) and len(self.flow.selected_node_ids()) == 1:
            side = {Qt.Key_Left: "left", Qt.Key_Right: "right",
                    Qt.Key_Up: "top", Qt.Key_Down: "bottom"}[k]
            self.flow.extend_from(self.flow.selected_node_ids()[0], side,
                                  force_new=bool(mods & Qt.ShiftModifier))
            return
        if k in moves and not (mods & Qt.ControlModifier) and self.flow.selected_node_ids():
            self.flow.nudge(*moves[k])
            return
        if k == Qt.Key_Escape:
            if self.flow.connect_mode:
                self.flow.set_connect_mode(False)
            elif self.flow.highlight:
                self.flow.clear_highlight()
            else:
                self.flow.clearSelection()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.update_cursor()
            return
        super().keyReleaseEvent(e)

    def _update_legend(self):
        h = self.flow.highlight
        if not h:
            self.hl_legend.hide()
            return
        if h.get("frame"):
            parts = [f"<span style='color:{HL_IN.name()}'>●</span> inside the boundary "
                     f"({len(h['inside'])})"]
            if h["up"]:
                parts.append(f"<span style='color:{HL_UP.name()}'>●</span> feeds in ({len(h['up'])})")
            if h["down"]:
                parts.append(f"<span style='color:{HL_DOWN.name()}'>●</span> leads to ({len(h['down'])})")
        else:
            parts = [f"<span style='color:{HL_ORIGIN.name()}'>●</span> selected box"]
            if h["up"] or h["up_e"]:
                parts.append(f"<span style='color:{HL_UP.name()}'>●</span> upstream ({len(h['up'])})")
            if h["down"] or h["down_e"]:
                parts.append(f"<span style='color:{HL_DOWN.name()}'>●</span> downstream ({len(h['down'])})")
        if h["direct"] and not h.get("frame"):
            parts.append("direct links only")
        self.hl_legend.setText("&nbsp;&nbsp;".join(parts) + "&nbsp;&nbsp;<i>Esc clears</i>")
        self.hl_legend.adjustSize()
        self._place_legend()
        self.hl_legend.show()
        self.hl_legend.raise_()

    def _place_legend(self):
        self.hl_legend.move(8, self.viewport().height() - self.hl_legend.height() - 8)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_legend()

    def insert_point(self) -> QPointF:
        """Where a new box goes: under the mouse if it's over the board,
        otherwise the middle of the view."""
        vp = self.viewport()
        local = vp.mapFromGlobal(QCursor.pos())
        if vp.rect().contains(local):
            return self.mapToScene(local)
        return self.mapToScene(vp.rect().center())

    def drawForeground(self, p: QPainter, rect: QRectF):
        if self.flow.node_items or self.flow.exporting:
            return
        p.save()
        p.resetTransform()
        p.setPen(MUTED)
        p.setFont(px_font(12))
        p.drawText(self.viewport().rect(), Qt.AlignCenter,
                   "Empty board\n\nB  add a box      N  add a note      A  draw arrows\n"
                   "Double-click the board to add a box   ·   F1 for all shortcuts")
        p.restore()
