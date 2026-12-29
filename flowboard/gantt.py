"""The Gantt page: a task table on the left and a timeline on the right.

Rows
  Tasks come from two places, and both behave the same here:
    * flowchart boxes with "Show in Gantt chart" ticked
    * Gantt-only tasks added on this page (no box on the board until you
      choose "Put on flowchart")
  Tasks can be grouped into user-defined, collapsible sections.  Ungrouped
  tasks come first, then each section in order.  Within a group, tasks are
  ordered so predecessors come first.

Links
  Arrows between boxes are dependencies.  On this page you can also link
  tasks by typing IDs in "Depends on", or by dragging from the dot at the
  end of a bar onto another bar.  Either way it's the same arrow, so it
  shows on the flowchart too.

GanttPainter draws the chart and is shared by the on-screen widget and the
PDF/SVG export, so what you print is what you see.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from PySide6.QtCore import (QAbstractTableModel, QDate, QItemSelectionModel, QMimeData, QModelIndex, QSize, QPointF, QRectF, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QBrush, QColor, QDrag, QFont, QPainterPathStroker, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDateEdit,
                               QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
                               QStyledItemDelegate, QTableView, QToolTip, QVBoxLayout, QWidget)

from .canvas import (HL_DIM, HL_DOWN, HL_IN, HL_ORIGIN, HL_UP, draw_status, highlight_role,
                     px_font)
from .model import Project
from .months import add_months, month_bounds
from .panels import PeopleDialog, PeoplePicker, from_qdate, swatch_icon, to_qdate

# Sizes below are for text size 100%.  set_text_scale() rescales them all
# (Gantt page "Text size" control, for presenting on a big screen).
SCALE = 1.0
ROW_H = 30
ROW_MIME = "application/x-flowboard-gantt-rows"
HEADER_H = 46
NAMES_W = 280          # task-name column width in exports
HEAD_SPLIT = 22        # height of the month row in the date header
TEXT_SCALES = [0.85, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0, 2.5, 3.0]   # quick picks in the list
TEXT_STEP = 0.05                    # A− / A+ move 5 percentage points
TEXT_MIN, TEXT_MAX = 0.5, 3.0


def set_text_scale(scale: float):
    """Make all Gantt text, rows and headers `scale` times their normal size."""
    global SCALE, ROW_H, HEADER_H, NAMES_W, HEAD_SPLIT
    SCALE = scale
    ROW_H = round(30 * scale)
    HEADER_H = round(46 * scale)
    NAMES_W = round(280 * scale)
    HEAD_SPLIT = round(22 * scale)


def S(v: float) -> float:
    """A size in pixels at the current text scale."""
    return v * SCALE


def gfont(pt: float, bold=False, italic=False):
    return px_font(pt * SCALE, bold, italic)
WEEKEND = QColor("#F3F4F6")
GRIDLINE = QColor("#E5E7EB")
TODAY = QColor("#EF4444")
CONFLICT = QColor("#DC2626")
TEXT = QColor("#1F2937")
MUTED = QColor("#6B7280")
LINK = QColor("#2563EB")
DUE = QColor("#B45309")      # due-date flags and the whole-job target line
OVERLAP = QColor("#7C3AED")  # tasks that start before a task they follow has finished
PARALLEL = QColor("#0D9488") # parallel links (allowed to run at the same time)
ZOOMS = [("Days (wide)", 36), ("Days", 24), ("Weeks", 12), ("Months", 5),
         ("Quarters", 2), ("Years", 0.8)]
MIN_DAY_W, MAX_DAY_W = 0.5, 60


def one_line(text: str) -> str:
    return " ".join(text.split()) or "(untitled)"


# ============================================================================
@dataclass
class GanttLayout:
    rows: list[tuple[str, int]]          # ("s", section_id) or ("t", node_id)
    deps: list[tuple[int, int]]
    ignored: list[tuple[int, int]]
    conflicts: set[tuple[int, int]]
    first: date
    days: int
    day_w: float
    section_info: dict = field(default_factory=dict)   # sid -> (start, end, count)
    outside: int = 0                                  # tasks outside a fixed range
    late: set = field(default_factory=set)            # tasks finishing after their due date
    overlap_days: dict = field(default_factory=dict)  # (pred, task) -> working days of overlap
    parallel: set = field(default_factory=set)        # (a, b) links that may run in parallel
    target: date | None = None                        # whole-job target date

    @property
    def width(self) -> float:
        return self.days * self.day_w

    @property
    def height(self) -> float:
        return HEADER_H + len(self.rows) * ROW_H

    @property
    def last(self) -> date:
        return self.first + timedelta(days=self.days - 1)

    def x(self, d: date) -> float:
        return (d - self.first).days * self.day_w

    def date_at(self, x: float) -> date:
        return self.first + timedelta(days=int(x // self.day_w))

    def task_rows(self) -> list[int]:
        return [i for k, i in self.rows if k == "t"]

    def row_of_task(self, nid) -> int | None:
        for r, (k, i) in enumerate(self.rows):
            if k == "t" and i == nid:
                return r
        return None


def _parse(iso):
    try:
        return date.fromisoformat(iso) if iso else None
    except ValueError:
        return None


def build_layout(project: Project, day_w: float, today: date | None = None,
                 pad_after: int = 28, visible: set | None = None) -> GanttLayout:
    """Work out rows and the date range.  pad_after: empty days after the
    last task when the range is automatic.  visible: only these tasks get
    rows (a search/filter is on); sections with none of them are left out."""
    today = today or date.today()
    order, ignored = project.task_order()
    ignored_set = set(ignored)
    deps = [d for d in project.dependencies() if d not in ignored_set]

    # rows: ungrouped tasks, then each section (header + its tasks unless collapsed)
    groups = project.gantt_groups()
    if visible is not None:
        groups = {k: [t for t in v if t in visible] for k, v in groups.items()}
    rows: list[tuple[str, int]] = [("t", t) for t in groups[None]]
    section_info = {}
    cal = project.calendar()
    for sec in project.ordered_sections():
        members = groups.get(sec.id, [])
        starts = [project.nodes[t].start for t in members if project.nodes[t].start]
        ends = [project.end_date(t) for t in members if project.nodes[t].start]
        section_info[sec.id] = (min(starts) if starts else None, max(ends) if ends else None,
                                len(members))
        if visible is not None and not members:
            continue                                   # filtered out completely
        rows.append(("s", sec.id))
        if not sec.collapsed:
            rows += [("t", t) for t in members]

    # date range: fixed by the user, or fitted to the tasks
    starts = [cal.next_workday(project.nodes[i].start) for i in order if project.nodes[i].start]
    ends = [project.end_date(i) for i in order if project.nodes[i].start]
    target = project.target_date()
    marks = [project.nodes[i].deadline for i in order if project.nodes[i].deadline]
    marks += [target] if target else []
    s = project.settings
    fixed_first, fixed_last = _parse(s.gantt_start), _parse(s.gantt_end)
    first = fixed_first or (min(starts + marks + [today]) - timedelta(days=7))
    if not fixed_first:
        first -= timedelta(days=first.weekday())            # start on a Monday
    last = fixed_last or (max(ends + marks + [today]) + timedelta(days=pad_after))
    if last < first:
        last = first + timedelta(days=30)
    outside = sum(1 for st, en in zip(starts, ends) if st < first or en > last)

    overlap_days = {k: v for k, v in project.overlaps().items() if k not in ignored_set}
    if not project.settings.flag_overlaps:
        overlap_days = {}
    conflicts = set(overlap_days)
    late = set(project.late_tasks())
    return GanttLayout(rows, deps, ignored, conflicts, first, (last - first).days + 1,
                       day_w, section_info=section_info, outside=outside, late=late,
                       target=target, overlap_days=overlap_days,
                       parallel=project.parallel_links())


# ============================================================================
class GanttPainter:
    """Draws the timeline and, for exports, the task table beside it.

    table=True (used by PDF/SVG/print) draws the same columns as the Gantt
    table on screen - ID, Task, People, Start, Days, End, Due, Done, Depends
    on - each made wide enough for its longest entry, so nothing is cut
    off.  Columns that are empty for every row are left out."""

    def __init__(self, project: Project, layout: GanttLayout, color_by="box", names_w=0.0,
                 table=False):
        self.project, self.L, self.color_by, self.names_w = project, layout, color_by, names_w
        self.cols: list[dict] = []
        if table:
            self._build_table()
            self.names_w = sum(c["w"] for c in self.cols)

    # ------------------------------------------------------ export table
    def _build_table(self):
        """Work out each column's text and the width it needs."""
        model = GanttTableModel(self.project)
        model.set_layout(self.L)
        self._model = model
        font, bold = gfont(9), gfont(9, bold=True)
        fm, fmb = QFontMetricsF(font), QFontMetricsF(bold)
        pad = S(8)
        swatch = S(16)
        align = {C_ID: Qt.AlignHCenter, C_DAYS: Qt.AlignHCenter, C_DONE: Qt.AlignHCenter}
        for c, title in enumerate(COLS):
            texts = [self.cell_text(r, c) for r in range(len(self.L.rows))]
            if c not in (C_ID, C_TASK) and not any(texts):
                continue                                   # nothing to show in this column
            widths = [fmb.horizontalAdvance(title)]
            for r, t in enumerate(texts):
                kind, rid = self.L.rows[r]
                extra = 0.0
                if c == C_TASK and kind == "t":
                    indent = S(18) if self.project.nodes[rid].section is not None else S(8)
                    extra = indent - pad + swatch
                widths.append((fmb if kind == "s" else fm).horizontalAdvance(t) + extra)
            self.cols.append({"c": c, "title": title, "w": max(widths) + 2 * pad + S(2),
                              "align": align.get(c, Qt.AlignLeft)})

    def cell_text(self, r: int, c: int) -> str:
        v = self._model.data(self._model.index(r, c), Qt.DisplayRole)
        text = "" if v is None else str(v).strip()
        kind, rid = self.L.rows[r]
        if kind == "s" and c == C_ID:
            return ""                      # the ▾/▸ goes with the section name instead
        if kind == "s" and c == C_TASK:
            sec = self.project.sections[rid]
            text = ("▸ " if sec.collapsed else "▾ ") + text
        return text

    def size(self):
        return self.names_w + self.L.width, self.L.height

    # --------------------------------------------------------- geometry
    def schedule_of(self, nid, preview=None):
        if preview and nid in preview:          # {nid: (start, duration)} while dragging
            return preview[nid]
        n = self.project.nodes[nid]
        return n.start, n.duration

    def bar_rect(self, row: int, nid: int, preview=None) -> QRectF | None:
        start, dur = self.schedule_of(nid, preview)
        if not start:
            return None
        cal = self.project.calendar()
        start = cal.next_workday(start)
        end = cal.end_date(start, dur)
        x0 = self.names_w + self.L.x(start)
        x1 = self.names_w + self.L.x(end) + self.L.day_w
        y = HEADER_H + row * ROW_H + S(7)
        return QRectF(x0, y, max(4.0, x1 - x0), ROW_H - S(14))

    def bar_color(self, nid) -> QColor:
        n = self.project.nodes[nid]
        if self.color_by == "person" and n.people and n.people[0] in self.project.people:
            return QColor(self.project.people[n.people[0]].color).lighter(150)
        c = QColor(n.color)
        if c.lightness() > 240:
            sec = self.project.sections.get(n.section)
            return QColor(sec.color).lighter(175) if sec else QColor("#BFDBFE")
        return c

    # ---------------------------------------------------------- painting
    def paint(self, p: QPainter, clip: QRectF, header_y=0.0, preview=None, selected=()):
        L, nw, dw = self.L, self.names_w, self.L.day_w
        cal = self.project.calendar()
        total_w, total_h = self.size()
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(clip, QColor("white"))

        d0 = max(0, int((clip.left() - nw) // dw) - 1)
        d1 = min(L.days, int((clip.right() - nw) // dw) + 2)

        # non-working days (skipped when zoomed far out – they'd just be grey noise)
        if dw >= 3:
            for i in range(d0, d1):
                d = L.first + timedelta(days=i)
                if not cal.is_workday(d):
                    p.fillRect(QRectF(nw + i * dw, HEADER_H, dw, total_h - HEADER_H), WEEKEND)
        # week or month lines
        p.setPen(QPen(GRIDLINE, 1))
        for i in range(d0, d1):
            d = L.first + timedelta(days=i)
            if (dw >= 3 and d.weekday() == 0) or (dw < 3 and d.day == 1):
                x = nw + i * dw
                p.drawLine(QPointF(x, HEADER_H), QPointF(x, total_h))

        # rows
        hl = getattr(self, "hl", None)
        for r, (kind, rid) in enumerate(L.rows):
            y = HEADER_H + r * ROW_H
            role = highlight_role(hl, "n", rid) if kind == "t" else None
            if role:
                band = QColor({"origin": HL_ORIGIN, "up": HL_UP, "inside": HL_IN}.get(role, HL_DOWN))
                band.setAlpha(38)
                p.fillRect(QRectF(0, y, total_w, ROW_H), band)
            if kind == "s":
                sec = self.project.sections[rid]
                band = QColor(sec.color)
                band.setAlpha(26)
                p.fillRect(QRectF(0, y, total_w, ROW_H), band)
            elif rid in selected:
                p.fillRect(QRectF(0, y, total_w, ROW_H), QColor(37, 99, 235, 28))
            p.setPen(QPen(GRIDLINE, 1))
            p.drawLine(QPointF(0, y + ROW_H), QPointF(total_w, y + ROW_H))

        # today
        today = date.today()
        if L.first <= today <= L.last:
            x = nw + L.x(today) + dw / 2
            p.setPen(QPen(TODAY, 1.5, Qt.DashLine))
            p.drawLine(QPointF(x, HEADER_H), QPointF(x, total_h))

        # whole-job target date
        if L.target and L.first <= L.target <= L.last:
            x = nw + L.x(L.target) + dw
            p.setPen(QPen(DUE, 2))
            p.drawLine(QPointF(x, HEADER_H), QPointF(x, total_h))

        self._paint_sections(p)
        self._paint_dependencies(p, preview)
        p.setOpacity(1.0)
        self._paint_bars(p, preview, selected)
        p.setOpacity(1.0)
        self._paint_deadlines(p, preview)
        if nw:
            self._paint_names(p)
        self._paint_header(p, clip, header_y)

    def _paint_sections(self, p):
        """Summary bracket from the section's first start to its last finish."""
        font = gfont(8, bold=True)
        p.setFont(font)
        for r, (kind, sid) in enumerate(self.L.rows):
            if kind != "s":
                continue
            sec = self.project.sections[sid]
            start, end, count = self.L.section_info.get(sid, (None, None, 0))
            y = HEADER_H + r * ROW_H
            label = f"{sec.name}  ·  {count} task{'s' if count != 1 else ''}"
            n_late = sum(1 for t in self.L.late if self.project.nodes[t].section == sid)
            if n_late:
                label += f"  ·  ⚠ {n_late} late"
            color = QColor(sec.color)
            if start:
                x0 = self.names_w + self.L.x(start)
                x1 = self.names_w + self.L.x(end) + self.L.day_w
                top = y + S(10)
                path = QPainterPath()
                path.moveTo(x0, top)
                path.lineTo(x1, top)
                path.lineTo(x1, top + S(12))
                path.lineTo(x1 - S(6), top + S(6))
                path.lineTo(x0 + S(6), top + S(6))
                path.lineTo(x0, top + S(12))
                path.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPath(path)
                lx = x1 + S(8)
            else:
                lx = self.names_w + S(8)
            if not self.names_w:   # on screen the name is in the table; repeat it by the bar
                p.setPen(color.darker(130))
                p.drawText(QRectF(lx, y, S(600), ROW_H), Qt.AlignVCenter | Qt.AlignLeft, label)

    def _paint_dependencies(self, p, preview):
        row_of = {nid: r for r, (k, nid) in enumerate(self.L.rows) if k == "t"}
        self.link_paths = []          # [(src, dst, path)] for clicking links
        chosen = getattr(self, "selected_link", None)
        for s, d in self.L.deps:
            if s not in row_of or d not in row_of:      # hidden in a collapsed section
                continue
            rs = self.bar_rect(row_of[s], s, preview)
            rd = self.bar_rect(row_of[d], d, preview)
            if not (rs and rd):
                continue
            if (s, d) in self.L.parallel:
                # parallel: start-to-start, dotted – "these run side by side"
                x1, y1 = rs.left(), rs.center().y()
                x2, y2 = rd.left(), rd.center().y()
                xm = min(x1, x2) - S(8)
                path = QPainterPath(QPointF(x1, y1))
                path.lineTo(xm, y1)
                path.lineTo(xm, y2)
                path.lineTo(x2 - 1, y2)
                self.link_paths.append((s, d, path))
                if chosen == (s, d):
                    self._paint_link_selected(p, path)
                p.setOpacity(HL_DIM if self._link_role(s, d) == "dim" else 1.0)
                p.setPen(QPen(PARALLEL, 1.4, Qt.DotLine))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                p.setPen(Qt.NoPen)
                p.setBrush(PARALLEL)
                p.drawPolygon(QPolygonF([QPointF(x2, y2), QPointF(x2 - 6, y2 - 4),
                                         QPointF(x2 - 6, y2 + 4)]))
                continue
            bad = (s, d) in self.L.conflicts
            color = OVERLAP if bad else QColor("#94A3B8")
            lr = self._link_role(s, d)
            if isinstance(lr, QColor):
                color = lr
            p.setOpacity(HL_DIM if lr == "dim" else 1.0)
            x1, y1 = rs.right(), rs.center().y()
            x2, y2 = rd.left(), rd.center().y()
            path = QPainterPath(QPointF(x1, y1))
            if x2 - x1 >= 12:
                path.lineTo(x1 + 6, y1)
                path.lineTo(x1 + 6, y2)
                path.lineTo(x2 - 1, y2)
            else:   # successor starts right after (or before) – go round
                ym = (rd.top() - 7) if y2 > y1 else (rd.bottom() + 7)
                path.lineTo(x1 + 6, y1)
                path.lineTo(x1 + 6, ym)
                path.lineTo(x2 - 8, ym)
                path.lineTo(x2 - 8, y2)
                path.lineTo(x2 - 1, y2)
            self.link_paths.append((s, d, path))
            if chosen == (s, d):
                self._paint_link_selected(p, path)
            p.setPen(QPen(color, 1.4, Qt.DashLine if bad else Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(x2, y2), QPointF(x2 - 6, y2 - 4), QPointF(x2 - 6, y2 + 4)]))

    @staticmethod
    def _paint_link_selected(p, path):
        """Blue glow under a link that has been clicked (Delete removes it)."""
        glow = QColor(LINK)
        glow.setAlpha(90)
        p.setPen(QPen(glow, 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def link_at(self, pos, tol=5.0):
        """The link line under pos, as (src, dst), or None."""
        st = QPainterPathStroker()
        st.setWidth(tol * 2)
        for s, d, path in reversed(getattr(self, "link_paths", [])):
            if st.createStroke(path).contains(pos):
                return (s, d)
        return None

    def _paint_bars(self, p, preview, selected):
        conflict_targets = {d for _, d in self.L.conflicts}
        cal = self.project.calendar()
        font = gfont(8)
        fm = QFontMetricsF(font)
        p.setFont(font)
        for r, (kind, nid) in enumerate(self.L.rows):
            if kind != "t":
                continue
            rect = self.bar_rect(r, nid, preview)
            if not rect:
                continue
            n = self.project.nodes[nid]
            hl = getattr(self, "hl", None)
            role = highlight_role(hl, "n", nid)
            p.setOpacity(HL_DIM if hl and role is None else 1.0)
            fill = self.bar_color(nid)
            late = nid in self.L.late
            overlapped = nid in conflict_targets
            border = CONFLICT if late else OVERLAP if overlapped else fill.darker(150)
            p.setPen(QPen(border, 2 if overlapped or late or nid in selected else 1))
            p.setBrush(fill)
            p.drawRoundedRect(rect, 4, 4)
            if overlapped and not (preview and nid in preview):
                # the part of this task that runs while a task it follows is
                # still going: purple cross-hatch
                for (s, d) in self.L.conflicts:
                    if d != nid:
                        continue
                    pn = self.project.nodes[s]
                    p_end = cal.end_date(pn.start, pn.duration)
                    x_end = self.names_w + self.L.x(p_end) + self.L.day_w
                    span = QRectF(rect.left(), rect.top(), min(rect.right(), x_end) - rect.left(),
                                  rect.height())
                    if span.width() > 0:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(124, 58, 237, 45))
                        p.drawRect(span)
                        p.setBrush(QBrush(QColor(124, 58, 237, 170), Qt.DiagCrossPattern))
                        p.drawRect(span)
            if late and not (preview and nid in preview):
                # the overrun past the due date is hatched red
                x_due = self.names_w + self.L.x(n.deadline) + self.L.day_w
                over = QRectF(x_due, rect.top(), rect.right() - x_due, rect.height())
                if over.width() > 0:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QBrush(QColor(220, 38, 38, 150), Qt.BDiagPattern))
                    p.drawRect(over)
                    p.setBrush(QColor(220, 38, 38, 40))
                    p.drawRect(over)
            if n.progress:
                done = QRectF(rect.left(), rect.top(), rect.width() * n.progress / 100, rect.height())
                dk = fill.darker(135)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(dk.red(), dk.green(), dk.blue(), 170))
                p.drawRoundedRect(done, 4, 4)
            if n.done:                      # ticked off: a green tick at the end of the bar
                r = min(S(6), rect.height() / 2 - 1)
                draw_status(p, QPointF(rect.right() - r - 3, rect.center().y()), "done", r)
            names = self.project.person_names(n.people)
            label = ", ".join(names)
            if n.done:
                label = ("✓ " + (f"{n.done_on:%d %b}" if n.done_on else "done") + "  " + label).strip()
            elif n.progress:
                label = f"{n.progress}%  {label}".strip()
            if label and n.deadline and not late:
                # keep the label clear of the due-date flag
                x_due = self.names_w + self.L.x(n.deadline) + self.L.day_w
                if x_due > rect.right() and x_due - rect.right() < 30:
                    rect = QRectF(rect.left(), rect.top(), x_due - rect.left() + 8, rect.height())
            if label:
                p.setPen(MUTED)
                p.drawText(QRectF(rect.right() + S(6), rect.top() - 2, S(400), rect.height() + 4),
                           Qt.AlignVCenter | Qt.AlignLeft, fm.elidedText(label, Qt.ElideRight, S(400)))

    def _link_role(self, s, d):
        """Colour for the Gantt link s -> d under the current highlight."""
        hl = getattr(self, "hl", None)
        if not hl:
            return None
        o = hl["origin"]
        inside = hl.get("inside", set())
        if s in inside and d in inside:
            return HL_IN
        if hl.get("frame"):                    # links crossing a highlighted boundary
            if s in inside and d in hl["down"]:
                return HL_DOWN
            if d in inside and s in hl["up"]:
                return HL_UP
            return "dim"
        if d in hl["down"] and (s == o or s in hl["down"]):
            return HL_DOWN
        if s in hl["up"] and (d == o or d in hl["up"]):
            return HL_UP
        return "dim"

    def _paint_deadlines(self, p, preview):
        """A flag on each row at the task's due date (red if it will be late)."""
        for r, (kind, nid) in enumerate(self.L.rows):
            if kind != "t":
                continue
            n = self.project.nodes[nid]
            if not n.deadline or not (self.L.first <= n.deadline <= self.L.last):
                continue
            x = self.names_w + self.L.x(n.deadline) + self.L.day_w
            y = HEADER_H + r * ROW_H
            color = CONFLICT if nid in self.L.late else DUE
            p.setPen(QPen(color, 1.5, Qt.DotLine))
            p.drawLine(QPointF(x, y + 3), QPointF(x, y + ROW_H - 3))
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(x, y + S(3)), QPointF(x + S(8), y + S(6.5)),
                                     QPointF(x, y + S(10))]))

    def _paint_names(self, p):
        """The task table on the left of an exported chart."""
        nw = self.names_w
        total_h = self.L.height
        p.fillRect(QRectF(0, HEADER_H, nw, total_h - HEADER_H), QColor("white"))
        font, bold = gfont(9), gfont(9, bold=True)
        pad = S(8)
        hl = getattr(self, "hl", None)
        for r, (kind, rid) in enumerate(self.L.rows):
            y = HEADER_H + r * ROW_H
            if kind == "s":
                sec = self.project.sections[rid]
                band = QColor(sec.color)
                band.setAlpha(26)
                p.fillRect(QRectF(0, y, nw, ROW_H), band)
            hr = highlight_role(hl, "n", rid) if kind == "t" else None
            if hr:
                band = QColor({"origin": HL_ORIGIN, "up": HL_UP, "inside": HL_IN}.get(hr, HL_DOWN))
                band.setAlpha(38)
                p.fillRect(QRectF(0, y, nw, ROW_H), band)
            x = 0.0
            for col in self.cols:
                c, w = col["c"], col["w"]
                text = self.cell_text(r, c)
                left = x + pad
                if kind == "s":
                    p.setFont(bold)
                    p.setPen(QColor(self.project.sections[rid].color).darker(140))
                else:
                    p.setFont(font)
                    fg = self._model.data(self._model.index(r, c), Qt.ForegroundRole)
                    p.setPen(fg if isinstance(fg, QColor) else TEXT)
                    if c == C_TASK:
                        n = self.project.nodes[rid]
                        indent = S(18) if n.section is not None else S(8)
                        p.save()
                        p.setPen(Qt.NoPen)
                        p.setBrush(self.bar_color(rid))
                        p.drawRoundedRect(QRectF(x + indent, y + ROW_H / 2 - S(5), S(10), S(10)), 2, 2)
                        p.restore()
                        left = x + indent + S(16)
                        if not n.on_flow:          # Gantt-only tasks in italics, as on screen
                            f = gfont(9, italic=True)
                            p.setFont(f)
                p.drawText(QRectF(left, y, x + w - pad - left, ROW_H),
                           Qt.AlignVCenter | col["align"] | Qt.TextDontClip, text)
                x += w
            p.setPen(QPen(GRIDLINE, 1))
            p.drawLine(QPointF(0, y + ROW_H), QPointF(nw, y + ROW_H))
        # column dividers
        p.setPen(QPen(GRIDLINE, 1))
        x = 0.0
        for col in self.cols[:-1]:
            x += col["w"]
            p.drawLine(QPointF(x, 0), QPointF(x, total_h))
        p.setPen(QPen(QColor("#9CA3AF"), 1))
        p.drawLine(QPointF(nw, 0), QPointF(nw, total_h))

    def _paint_header(self, p, clip, header_y):
        L, nw, dw = self.L, self.names_w, self.L.day_w
        top = header_y
        p.fillRect(QRectF(clip.left(), top, clip.width(), HEADER_H), QColor("#F9FAFB"))
        p.setPen(QPen(QColor("#9CA3AF"), 1))
        p.drawLine(QPointF(clip.left(), top + HEADER_H), QPointF(clip.right(), top + HEADER_H))
        p.setPen(QPen(GRIDLINE, 1))
        p.drawLine(QPointF(clip.left(), top + HEAD_SPLIT), QPointF(clip.right(), top + HEAD_SPLIT))

        top_font, small = gfont(9, bold=True), gfont(8)
        d0 = max(0, int((clip.left() - nw) // dw) - 400)
        d1 = min(L.days, int((clip.right() - nw) // dw) + 2)
        cal = self.project.calendar()
        month_w = 30 * dw

        def next_month(d):
            return (d.replace(day=28) + timedelta(days=4)).replace(day=1)

        # top row: months (or years when zoomed far out)
        p.setFont(top_font)
        i = d0
        while i < d1:
            d = L.first + timedelta(days=i)
            if month_w >= S(34):
                nxt = next_month(d)
                label = d.strftime("%B %Y") if month_w > S(90) else d.strftime("%b %y")
            else:
                nxt = date(d.year + 1, 1, 1)
                label = str(d.year)
            j = min(L.days, (nxt - L.first).days)
            x0, x1 = nw + i * dw, nw + j * dw
            p.setPen(QPen(GRIDLINE, 1))
            p.drawLine(QPointF(x1, top), QPointF(x1, top + HEAD_SPLIT))
            if x1 - x0 > S(24):
                p.setPen(TEXT)
                p.drawText(QRectF(x0 + 5, top, x1 - x0 - 7, HEAD_SPLIT), Qt.AlignVCenter | Qt.AlignLeft, label)
            i = max(j, i + 1)

        # bottom row: days, weeks or months
        p.setFont(small)
        for i in range(d0, d1):
            d = L.first + timedelta(days=i)
            x = nw + i * dw
            if dw >= S(18):
                p.setPen(MUTED if not cal.is_workday(d) else TEXT)
                label = f"{'MTWTFSS'[d.weekday()]}{d.day}" if dw >= S(26) else str(d.day)
                p.drawText(QRectF(x, top + HEAD_SPLIT, dw, HEADER_H - HEAD_SPLIT), Qt.AlignCenter, label)
            elif dw * 7 >= S(28):
                if d.weekday() == 0:
                    p.setPen(TEXT)
                    p.drawText(QRectF(x + 3, top + HEAD_SPLIT, dw * 7, HEADER_H - HEAD_SPLIT), Qt.AlignVCenter | Qt.AlignLeft,
                               f"{d.day} {d:%b}" if dw * 7 >= S(48) else str(d.day))
            elif d.day == 1 and month_w >= S(14):
                p.setPen(TEXT)
                label = d.strftime("%b") if month_w >= S(30) else d.strftime("%b")[0]
                p.drawText(QRectF(x + 2, top + HEAD_SPLIT, month_w, HEADER_H - HEAD_SPLIT), Qt.AlignVCenter | Qt.AlignLeft, label)
            if (dw >= 3 and d.weekday() == 0) or (dw < 3 and d.day == 1):
                p.setPen(QPen(GRIDLINE, 1))
                p.drawLine(QPointF(x, top + HEAD_SPLIT), QPointF(x, top + HEADER_H))

        if L.target and L.first <= L.target <= L.last:
            x = nw + L.x(L.target) + dw
            p.setPen(QPen(DUE, 2))
            p.drawLine(QPointF(x, top + HEAD_SPLIT), QPointF(x, top + HEADER_H))
            p.setFont(gfont(8, bold=True))
            tag = QRectF(x - S(70), top + 2, S(66), S(18))
            p.fillRect(tag, QColor("#F9FAFB"))
            p.drawText(tag, Qt.AlignVCenter | Qt.AlignRight, f"Target {L.target:%d %b}")

        if nw:
            p.fillRect(QRectF(0, top, nw, HEADER_H), QColor("#F9FAFB"))
            p.setFont(top_font)
            x = 0.0
            for col in self.cols:
                p.setPen(TEXT)
                p.drawText(QRectF(x + S(8), top, col["w"] - S(16), HEADER_H),
                           Qt.AlignVCenter | col["align"] | Qt.TextDontClip, col["title"])
                x += col["w"]
                if col is not self.cols[-1]:
                    p.setPen(QPen(GRIDLINE, 1))
                    p.drawLine(QPointF(x, top), QPointF(x, top + HEADER_H))
            p.setPen(QPen(QColor("#9CA3AF"), 1))
            p.drawLine(QPointF(0, top + HEADER_H), QPointF(nw, top + HEADER_H))
            p.drawLine(QPointF(nw, top), QPointF(nw, top + HEADER_H))


# ============================================================================
class GanttChart(QWidget):
    """Interactive timeline.

    Drag a bar to move it, drag its right end to change its length, drag the
    blue dot past its end onto another bar to link them, double-click an
    empty row to schedule it, click a section row to collapse/expand it."""
    activated = Signal(int)
    clicked = Signal(int, bool)               # task id, add to selection (Shift/Ctrl)
    reorder_requested = Signal(int, int)      # task id, insert-before row index
    zoom_step = Signal(int)
    text_step = Signal(int)
    menu_requested = Signal(str, int, object, object)   # kind, id, global pos, date
    link_menu_requested = Signal(int, int, object)     # src, dst, global pos
    band_selected = Signal(object)                     # set of task ids (Shift+drag box)
    escape_pressed = Signal()
    delete_link_requested = Signal(int, int)

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.gp: GanttPainter | None = None
        self.preview = None
        self.selected: set[int] = set()
        self.header_y = 0
        self._drag = None
        self._link = None           # {"src": nid, "pos": QPointF}
        self._hover_nid = None
        self.selected_link = None   # (src, dst) of a clicked link line
        self.highlight = None       # connection highlight shared with the flowchart
        self._band = None           # Shift+drag selection box
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)    # so Delete reaches a selected link

    def set_layout(self, layout: GanttLayout, color_by: str):
        self.gp = GanttPainter(self.project, layout, color_by)
        if self.selected_link and self.selected_link not in set(layout.deps):
            self.selected_link = None
        w, h = self.gp.size()
        self.setFixedSize(int(w) + 1, max(int(h) + 1, 200))
        self.update()

    def paintEvent(self, e):
        if not self.gp:
            return
        p = QPainter(self)
        self.gp.selected_link = self.selected_link
        self.gp.hl = self.highlight
        self.gp.paint(p, QRectF(e.rect()), header_y=self.header_y,
                      preview=self.preview, selected=self.selected)
        if self._band:
            band = QRectF(self._band["o"], self._band["cur"]).normalized()
            fill = QColor(LINK)
            fill.setAlpha(30)
            p.setPen(QPen(LINK, 1.2, Qt.DashLine))
            p.setBrush(fill)
            p.drawRect(band)
        # link dot on the hovered bar, and the rubber band while linking
        hover = self._link["src"] if self._link else self._hover_nid
        if hover is not None:
            dot = self._link_dot(hover)
            if dot:
                p.setPen(QPen(QColor("white"), 1.5))
                p.setBrush(LINK)
                p.drawEllipse(dot, 5, 5)
        if self._link:
            dot = self._link_dot(self._link["src"])
            if dot:
                p.setPen(QPen(LINK, 1.6, Qt.DashLine))
                p.drawLine(dot, self._link["pos"])
        if self._drag and self._drag.get("axis") == "rows" and self._drag["insert"] is not None:
            # where the row will land
            y = HEADER_H + self._drag["insert"] * ROW_H
            p.setPen(QPen(LINK, 2.5))
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
            p.setBrush(LINK)
            p.drawEllipse(QPointF(5, y), 4, 4)
        if not self.gp.L.rows:
            p.setPen(MUTED)
            p.setFont(gfont(11))
            p.drawText(QRectF(20, HEADER_H + self.header_y + 20, 700, 60), Qt.AlignLeft,
                       "No tasks yet. Every box on the flowchart becomes a row here,\n"
                       "or press “+ Task” to add a Gantt-only task.")

    # ------------------------------------------------------------ helpers
    def _row_at(self, pos) -> int | None:
        if pos.y() < self.header_y + HEADER_H:
            return None
        r = int((pos.y() - HEADER_H) // ROW_H)
        return r if self.gp and 0 <= r < len(self.gp.L.rows) else None

    def _link_dot(self, nid) -> QPointF | None:
        r = self.gp.L.row_of_task(nid)
        rect = self.gp.bar_rect(r, nid, self.preview) if r is not None else None
        return QPointF(rect.right() + 9, rect.center().y()) if rect else None

    def _hit(self, pos):
        """(row, kind, id, mode) where mode is None/'move'/'resize'/'link'."""
        r = self._row_at(pos)
        if r is None:
            return None, None, None, None
        kind, rid = self.gp.L.rows[r]
        if kind == "s":
            return r, kind, rid, None
        rect = self.gp.bar_rect(r, rid)
        if rect:
            dot = QPointF(rect.right() + 9, rect.center().y())
            if (pos - dot).manhattanLength() <= 9:
                return r, kind, rid, "link"
            if rect.adjusted(-2, -3, 3, 3).contains(pos):
                return r, kind, rid, ("resize" if pos.x() >= rect.right() - 7 else "move")
        return r, kind, rid, None

    # -------------------------------------------------------------- mouse
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.gp:
            return
        pos = e.position()
        r, kind, rid, mode = self._hit(pos)
        if kind == "s":
            sec = self.project.sections[rid]
            self.project.update_section(rid, undoable=False, collapsed=not sec.collapsed)
            return
        # Shift+drag from anywhere off a bar draws a selection box
        if e.modifiers() & Qt.ShiftModifier and mode is None and kind != "s":
            self._band = {"o": pos, "cur": pos, "base": set(self.selected), "moved": False,
                          "rid": rid if kind == "t" else None}
            return
        # a click on a link line (not on a bar) selects that link
        link = self.gp.link_at(pos) if mode is None else None
        if link is not None:
            self.selected_link = link
            self.setFocus()
            self.update()
            return
        if self.selected_link is not None:
            self.selected_link = None
            self.update()
        additive = bool(e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
        in_group = kind == "t" and rid in self.selected and len(self.selected) > 1
        if kind == "t" and not (in_group and not additive):
            self.clicked.emit(rid, additive)
        if mode == "link":
            self._link = {"src": rid, "pos": pos}
        elif kind == "t":
            # on a bar: drag sideways to change dates, or up/down to shuffle the row.
            # off the bar (anywhere else on the row): drag up/down to shuffle.
            n = self.project.nodes[rid]
            # dragging one of several selected bars moves them all together
            members = (sorted(self.selected) if in_group and not additive and mode != "resize"
                       else [rid])
            group = {m: (self.project.nodes[m].start, self.project.nodes[m].duration)
                     for m in members if m in self.project.nodes}
            self._drag = {"nid": rid, "mode": mode or "row", "x0": pos.x(), "y0": pos.y(),
                          "start": n.start, "dur": n.duration, "group": group,
                          "defer_click": in_group and not additive,
                          "end": self.project.end_date(rid), "axis": None, "insert": None}

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._band:
            self._band["cur"] = pos
            if (pos - self._band["o"]).manhattanLength() > 3:
                self._band["moved"] = True
                self.band_selected.emit(self._band["base"] | self._in_band())
            self.update()
            return
        if self._link:
            self._link["pos"] = pos
            self.update()
            return
        if self._drag:
            d = self._drag
            dx, dy = pos.x() - d["x0"], pos.y() - d["y0"]
            if d["axis"] is None:          # decide once: dates (sideways) or row order (up/down)
                if d["mode"] in ("move", "row") and abs(dy) > ROW_H * 0.5 and abs(dy) > abs(dx):
                    d["axis"] = "rows"
                elif d["mode"] != "row" and abs(dx) > 3:
                    d["axis"] = "dates"
                else:
                    return
            if d["axis"] == "rows":
                n_rows = len(self.gp.L.rows)
                d["insert"] = max(0, min(n_rows, round((pos.y() - HEADER_H) / ROW_H)))
                self.setCursor(Qt.SizeVerCursor)
                self.update()
                return
            delta = round(dx / self.gp.L.day_w)
            cal = self.project.calendar()
            if d["mode"] == "move":
                self.preview = {m: (st + timedelta(days=delta), du)
                                for m, (st, du) in d["group"].items() if st}
            else:
                end = max(d["end"] + timedelta(days=delta), d["start"])
                self.preview = {d["nid"]: (d["start"],
                                           cal.workdays_between(cal.next_workday(d["start"]), end))}
            self.update()
            return
        if not self.gp:
            return
        r, kind, rid, mode = self._hit(pos)
        if mode is None:
            link = self.gp.link_at(pos)
            if link is not None:
                s, d = link
                name = lambda i: one_line(self.project.nodes[i].text)[:40]
                self.setCursor(Qt.PointingHandCursor)
                QToolTip.showText(e.globalPosition().toPoint(),
                                  f"Link #{s} {name(s)} → #{d} {name(d)}<br>"
                                  "<i>Click to select, then Delete to remove · right-click for options</i>",
                                  self)
                return
        hover = rid if kind == "t" and (mode or self._row_at(pos) is not None) else None
        if hover != self._hover_nid:
            self._hover_nid = hover
            self.update()
        self.setCursor(Qt.SizeHorCursor if mode == "resize" else
                       Qt.OpenHandCursor if mode == "move" else
                       Qt.CrossCursor if mode == "link" else
                       Qt.PointingHandCursor if kind == "s" else Qt.ArrowCursor)
        if kind == "t" and mode in ("move", "resize"):
            n = self.project.nodes[rid]
            end = self.project.end_date(rid)
            people = ", ".join(self.project.person_names(n.people)) or "nobody assigned"
            where = "flowchart box" if n.on_flow else "Gantt-only task"
            due = ""
            if n.deadline:
                slack = self.project.slack(rid)
                due = f"<br>Due {n.deadline:%a %d %b %Y} – " + (
                    f"<span style='color:#DC2626'>{-slack} working day(s) late</span>" if slack < 0
                    else "on the day" if slack == 0 else f"{slack} working day(s) to spare")
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"<b>#{rid} {one_line(n.text)}</b><br>{n.start:%a %d %b} – {end:%a %d %b %Y}"
                              f"<br>{n.duration} working day(s) · {n.progress}% done<br>{people}"
                              f"{due}<br><i>{where}</i>", self)
        elif mode == "link":
            QToolTip.showText(e.globalPosition().toPoint(),
                              "Drag onto another bar to make it wait for this one", self)
        elif kind == "s":
            QToolTip.showText(e.globalPosition().toPoint(), "Click to collapse / expand", self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, e):
        if self._hover_nid is not None and not self._link:
            self._hover_nid = None
            self.update()

    def _in_band(self) -> set:
        """Tasks whose bar (or, if unscheduled, whose row) the box touches."""
        band = QRectF(self._band["o"], self._band["cur"]).normalized()
        out = set()
        for r, (kind, nid) in enumerate(self.gp.L.rows):
            if kind != "t":
                continue
            rect = self.gp.bar_rect(r, nid)
            if rect is None:
                rect = QRectF(0, HEADER_H + r * ROW_H, self.width(), ROW_H)
            if rect.intersects(band):
                out.add(nid)
        return out

    def mouseReleaseEvent(self, e):
        if self._band:
            b, self._band = self._band, None
            if not b["moved"] and b["rid"] is not None:     # Shift+click on an empty row
                self.clicked.emit(b["rid"], True)
            self.update()
            return
        if self._link:
            src = self._link["src"]
            self._link = None
            r, kind, rid, _ = self._hit(e.position())
            if kind == "t" and rid != src:
                if not self.project.add_edge(src, rid):
                    QToolTip.showText(e.globalPosition().toPoint(), "Already linked", self)
            self.update()
            return
        if not self._drag:
            return
        d, prev = self._drag, self.preview
        self._drag, self.preview = None, None
        if d["axis"] == "rows":
            if d["insert"] is not None:
                self.reorder_requested.emit(d["nid"], d["insert"])
            self.update()
            return
        if d["axis"] is None and d.get("defer_click"):
            self.clicked.emit(d["nid"], False)      # plain click inside a group: just this one
        changes = {}
        cal = self.project.calendar()
        for m, (st, du) in (prev or {}).items():
            old = d["group"].get(m, (d["start"], d["dur"]))
            if (st, du) != old:
                changes[m] = {"start": cal.next_workday(st), "duration": du}
        if changes:
            self.project.update_many(changes)        # one undo step for the whole group
        self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        r, kind, rid, mode = self._hit(pos)
        if kind != "t":
            return
        if mode in ("move", "resize"):
            self.activated.emit(rid)
        elif self.project.nodes[rid].start is None:
            day = self.gp.L.date_at(pos.x())
            self.project.update_node(rid, start=self.project.calendar().next_workday(day))

    def keyPressEvent(self, e):
        if self.selected_link and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            s, d = self.selected_link
            self.selected_link = None
            self.delete_link_requested.emit(s, d)
            return
        if self.selected_link and e.key() == Qt.Key_Escape:
            self.selected_link = None
            self.update()
            return
        if e.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        if not self.gp:
            return
        r, kind, rid, mode = self._hit(QPointF(e.pos()))
        link = self.gp.link_at(QPointF(e.pos())) if mode is None else None
        if link is not None:
            self.selected_link = link
            self.update()
            self.link_menu_requested.emit(link[0], link[1], e.globalPos())
            return
        day = self.project.calendar().next_workday(self.gp.L.date_at(e.pos().x()))
        self.menu_requested.emit(kind or "", rid if rid is not None else -1, e.globalPos(), day)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier and e.modifiers() & Qt.ShiftModifier:
            self.text_step.emit(1 if (e.angleDelta().y() or e.angleDelta().x()) > 0 else -1)
            e.accept()
        elif e.modifiers() & Qt.ControlModifier:
            self.zoom_step.emit(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            e.ignore()


# ============================================================================
COLS = ["ID", "Task", "People", "Start", "Days", "End", "Due", "Done", "Depends on"]
C_ID, C_TASK, C_PEOPLE, C_START, C_DAYS, C_END, C_DUE, C_DONE, C_DEPS = range(9)
BASE_COL_WIDTHS = {C_ID: 40, C_TASK: 230, C_PEOPLE: 120, C_START: 100, C_DAYS: 44,
                   C_END: 100, C_DUE: 104, C_DONE: 74, C_DEPS: 80}


class GanttTableModel(QAbstractTableModel):
    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.rows: list[tuple[str, int]] = []
        self.layout: GanttLayout | None = None
        self.conflict_ids: set[int] = set()
        self.highlight = None

    def set_layout(self, layout: GanttLayout):
        self.layout = layout
        self.conflict_ids = {d for _, d in layout.conflicts}
        if layout.rows != self.rows:
            self.beginResetModel()
            self.rows = list(layout.rows)
            self.endResetModel()
        elif self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(COLS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[section]
        if orientation == Qt.Horizontal and role == Qt.ToolTipRole:
            return {C_ID: "Task number – use it in 'Depends on'",
                    C_DEPS: "IDs of tasks that must finish first, e.g. 12, 15"}.get(section)
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled
        kind, _ = self.rows[index.row()]
        c = index.column()
        if kind == "s":
            return f | Qt.ItemIsEditable if c == C_TASK else f
        if c == C_DONE:
            return f | Qt.ItemIsEditable | Qt.ItemIsUserCheckable     # tick box + % complete
        return f if c in (C_ID, C_PEOPLE) else f | Qt.ItemIsEditable

    def predecessors(self, nid) -> list[int]:
        """Direct task predecessors (arrows into this task from other tasks)."""
        p = self.project
        return sorted({e.src for e in p.edges.values()
                       if e.dst == nid and e.dependency and e.src in p.nodes and p.nodes[e.src].is_task})

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        kind, rid = self.rows[index.row()]
        c = index.column()
        if kind == "s":
            return self._section_data(rid, c, role)
        n = self.project.nodes.get(rid)
        if n is None:
            return None
        end = self.project.end_date(rid)
        if role == Qt.DisplayRole:
            if c == C_ID:
                return rid
            if c == C_TASK:
                return ("    " if n.section is not None else "") + one_line(n.text)
            if c == C_PEOPLE:
                return ", ".join(self.project.person_names(n.people))
            if c == C_START:
                return f"{n.start:%a %d %b %y}" if n.start else ""
            if c == C_DAYS:
                return n.duration
            if c == C_END:
                return f"{end:%a %d %b %y}" if end else ""
            if c == C_DUE:
                if not n.deadline:
                    return ""
                slack = self.project.slack(rid)
                flag = "⚠ " if slack is not None and slack < 0 else ""
                return f"{flag}{n.deadline:%a %d %b %y}"
            if c == C_DONE:
                return f"{n.progress}%"
            if c == C_DEPS:
                return ", ".join(map(str, self.predecessors(rid)))
        if role == Qt.EditRole:
            if c == C_TASK:
                return n.text
            if c == C_START:
                return to_qdate(n.start or date.today())
            if c == C_END:
                return to_qdate(end or n.start or date.today())
            if c == C_DUE:
                return to_qdate(n.deadline or end or date.today())
            if c == C_DAYS:
                return n.duration
            if c == C_DONE:
                return n.progress
            if c == C_DEPS:
                return ", ".join(map(str, self.predecessors(rid)))
        if role == Qt.CheckStateRole and c == C_DONE:
            return Qt.Checked if n.done else Qt.Unchecked
        if role == Qt.DecorationRole and c == C_TASK:
            col = n.color if n.color.upper() != "#FFFFFF" else "#CBD5E1"
            return swatch_icon(col, 10)
        if self.highlight and role in (Qt.BackgroundRole, Qt.ForegroundRole):
            hr = highlight_role(self.highlight, "n", rid)
            if role == Qt.BackgroundRole and hr:
                band = QColor({"origin": HL_ORIGIN, "up": HL_UP, "inside": HL_IN}.get(hr, HL_DOWN))
                band.setAlpha(45)
                return band
            if role == Qt.ForegroundRole and hr is None:
                return QColor("#B6BCC6")              # faded: not connected
        if role == Qt.ForegroundRole:
            if c == C_START and rid in self.conflict_ids:
                return QColor(OVERLAP)
            if c in (C_DUE, C_END) and rid in self.project.late_tasks():
                return QColor(CONFLICT)
            if (not n.start and c in (C_START, C_END)) or c == C_ID:
                return QColor(MUTED)
        if role == Qt.ForegroundRole and c == C_TASK and n.done:
            return QColor(MUTED)
        if role == Qt.FontRole and c == C_TASK and (not n.on_flow or n.done):
            f = QFont()
            f.setItalic(not n.on_flow)  # italic = Gantt-only (not on the flowchart)
            f.setStrikeOut(n.done)      # struck through = ticked off
            return f
        if role == Qt.ToolTipRole:
            if c == C_START and rid in self.conflict_ids:
                lines = [f"Overlaps #{s} {one_line(self.project.nodes[s].text)[:40]} by {days} "
                         f"working day(s)" for (s, d), days in self.layout.overlap_days.items()
                         if d == rid]
                return "\n".join(lines) + ("\nRight-click → Remove overlap, or make the link "
                                           "parallel to allow it without a flag.")
            if c == C_PEOPLE:
                return "Double-click to assign people"
            if c == C_DONE:
                done = f"Completed {n.done_on:%a %d %b %y}" if n.done and n.done_on else \
                    {"todo": "Not started", "doing": "In progress"}.get(n.status, "")
                return done + "\nTick to mark complete · double-click to type a %"
            if c == C_TASK:
                return one_line(n.text) + ("" if n.on_flow else "\n(Gantt-only – not on the flowchart)")
            if c == C_START and not n.start:
                return "Double-click to schedule. Delete to unschedule."
            if c == C_DEPS:
                return "Type the IDs of tasks that must finish first, separated by commas"
            if c == C_DUE:
                slack = self.project.slack(rid)
                if not n.deadline:
                    return "Double-click to set a date to finish by"
                if slack is None:
                    return "Not scheduled yet"
                return (f"{-slack} working day(s) late" if slack < 0 else
                        "Finishes on the due date" if slack == 0 else
                        f"{slack} working day(s) to spare") + "  ·  Delete to clear"
        if role == Qt.TextAlignmentRole and c in (C_ID, C_DAYS, C_DONE):
            return int(Qt.AlignCenter)
        return None

    def _section_data(self, sid, c, role):
        sec = self.project.sections.get(sid)
        if sec is None:
            return None
        start, end, count = self.layout.section_info.get(sid, (None, None, 0)) if self.layout else (None, None, 0)
        if role == Qt.DisplayRole:
            if c == C_ID:
                return "▸" if sec.collapsed else "▾"
            if c == C_TASK:
                return sec.name
            if c == C_PEOPLE:
                return f"{count} task{'s' if count != 1 else ''}"
            if c == C_START and start:
                return f"{start:%a %d %b %y}"
            if c == C_END and end:
                return f"{end:%a %d %b %y}"
            if c == C_DAYS and start:
                return self.project.calendar().workdays_between(start, end)
        if role == Qt.EditRole and c == C_TASK:
            return sec.name
        if role == Qt.FontRole:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.BackgroundRole:
            col = QColor(sec.color)
            col.setAlpha(40)
            return col
        if role == Qt.ForegroundRole:
            return QColor(sec.color).darker(140)
        if role == Qt.TextAlignmentRole and c in (C_ID, C_DAYS):
            return int(Qt.AlignCenter)
        if role == Qt.ToolTipRole:
            return "Click ▾/▸ to collapse or expand · double-click the name to rename · right-click for more"
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.isValid() and index.column() == C_DONE:
            kind, rid = self.rows[index.row()]
            if kind == "t":
                checked = value in (Qt.Checked, Qt.Checked.value, 2)
                self.project.set_done([rid], checked)
            return True
        if role != Qt.EditRole or not index.isValid():
            return False
        kind, rid = self.rows[index.row()]
        c = index.column()
        p = self.project
        if kind == "s":
            if c == C_TASK and str(value).strip():
                p.update_section(rid, name=str(value).strip())
            return True
        n = p.nodes[rid]
        cal = p.calendar()
        if c == C_TASK:
            p.update_node(rid, text=str(value))
        elif c == C_START:
            p.update_node(rid, start=cal.next_workday(from_qdate(value)))
        elif c == C_END:
            end = from_qdate(value)
            start = n.start or end
            if end < start:
                start = end
            p.update_node(rid, start=start, duration=cal.workdays_between(cal.next_workday(start), end))
        elif c == C_DUE:
            p.update_node(rid, deadline=from_qdate(value))
        elif c == C_DAYS:
            p.update_node(rid, duration=int(value))
        elif c == C_DONE:
            p.update_node(rid, progress=int(value))
        elif c == C_DEPS:
            self.set_predecessors(rid, str(value))
        return True

    def set_predecessors(self, nid: int, text: str):
        """Make the task's dependency arrows match the typed list of IDs."""
        p = self.project
        wanted = {int(t) for t in re.findall(r"\d+", text)}
        wanted = {i for i in wanted if i in p.nodes and p.nodes[i].is_task and i != nid}
        current = set(self.predecessors(nid))
        with p.batch():
            for e in list(p.edges.values()):
                if e.dst == nid and e.dependency and e.src in current - wanted:
                    p.delete(edge_ids=[e.id])
            for src in wanted - current:
                existing = next((e for e in p.edges.values() if e.src == src and e.dst == nid), None)
                if existing:
                    p.update_edge(existing.id, dependency=True)
                else:
                    p.add_edge(src, nid)


class GanttDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        c = index.column()
        if c in (C_START, C_END, C_DUE):
            ed = QDateEdit(parent)
            ed.setCalendarPopup(True)
            ed.setDisplayFormat("ddd dd/MM/yyyy")
            return ed
        if c == C_DAYS:
            ed = QSpinBox(parent)
            ed.setRange(1, 9999)
            return ed
        if c == C_DONE:
            ed = QSpinBox(parent)
            ed.setRange(0, 100)
            ed.setSingleStep(10)
            ed.setSuffix(" %")
            return ed
        return super().createEditor(parent, option, index)


class GanttTable(QTableView):
    """The task table.  Rows can be dragged up and down to shuffle them
    (drag a section header to move the whole section)."""

    def __init__(self, page: "GanttPage"):
        super().__init__()
        self.page = page
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDragDropOverwriteMode(False)

    def startDrag(self, actions):
        # Our own drag so Qt never deletes rows after the drop – the move is
        # done on the project, and the table rebuilds itself from that.
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        if not rows:
            return
        mime = QMimeData()
        mime.setData(ROW_MIME, ",".join(map(str, rows)).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.MoveAction)

    def _drop_index(self, e) -> int:
        """Row index the dragged rows go in front of."""
        pos = e.position().toPoint()
        idx = self.indexAt(pos)
        if not idx.isValid():
            return self.model().rowCount()
        rect = self.visualRect(idx)
        return idx.row() + (1 if pos.y() > rect.center().y() else 0)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(ROW_MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(ROW_MIME):
            self._drop_line = self._drop_index(e)
            self.viewport().update()
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._drop_line = None
        self.viewport().update()

    def dropEvent(self, e):
        self._drop_line = None
        self.viewport().update()
        if not e.mimeData().hasFormat(ROW_MIME):
            e.ignore()
            return
        rows = [int(x) for x in bytes(e.mimeData().data(ROW_MIME)).decode().split(",") if x]
        e.setDropAction(Qt.CopyAction)     # nothing for Qt to remove afterwards
        e.accept()
        self.page.move_rows(rows, self._drop_index(e))

    def paintEvent(self, e):
        super().paintEvent(e)
        line = getattr(self, "_drop_line", None)
        if line is not None:
            n = self.model().rowCount()
            y = (self.rowViewportPosition(line) if line < n else
                 self.rowViewportPosition(n - 1) + self.rowHeight(n - 1) if n else 0)
            p = QPainter(self.viewport())
            p.setPen(QPen(LINK, 2.5))
            p.drawLine(0, y, self.viewport().width(), y)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:      # Ctrl+wheel over the table: text size
            self.page.text_step(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
            return
        super().wheelEvent(e)

    def keyPressEvent(self, e):
        idx = self.currentIndex()
        if self.state() != QAbstractItemView.EditingState:
            if e.key() == Qt.Key_Escape and self.page.chart.highlight:
                self.page.clear_highlight_requested.emit()
                return
            if e.modifiers() & Qt.AltModifier and e.key() in (Qt.Key_Up, Qt.Key_Down):
                self.page.nudge_rows(-1 if e.key() == Qt.Key_Up else 1)
                return
            if e.key() in (Qt.Key_Insert,) or (e.key() == Qt.Key_T and e.modifiers() & Qt.ControlModifier):
                self.page.add_task()
                return
            if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and idx.isValid():
                if self.page.delete_key(idx):
                    return
        super().keyPressEvent(e)


# ============================================================================
class GanttPage(QWidget):
    show_on_flowchart = Signal(int)
    place_on_flowchart = Signal(list)
    message = Signal(str)
    highlight_requested = Signal(int, bool, bool, bool, bool)   # id, up, down, direct, loops
    clear_highlight_requested = Signal()

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.layout_: GanttLayout | None = None
        self._loading = False
        self.visible: set | None = None      # task ids a search/filter lets through

        # toolbar, row 1: structure ------------------------------------------
        bar1 = QHBoxLayout()
        b = QPushButton("+ Task")
        b.setToolTip("Add a Gantt-only task (Insert or Ctrl+T in the table)")
        b.clicked.connect(lambda: self.add_task())
        bar1.addWidget(b)
        b = QPushButton("+ Section")
        b.setToolTip("New collapsible section; the selected tasks go into it")
        b.clicked.connect(self.new_section)
        bar1.addWidget(b)
        b = QPushButton("Collapse all")
        b.clicked.connect(lambda: project.set_all_collapsed(True))
        bar1.addWidget(b)
        b = QPushButton("Expand all")
        b.clicked.connect(lambda: project.set_all_collapsed(False))
        bar1.addWidget(b)
        bar1.addSpacing(14)
        b = QPushButton("Auto-schedule from links")
        b.setToolTip("Give every task a start date so it begins after the tasks\n"
                     "it depends on have finished. Tasks are never moved earlier.")
        b.clicked.connect(self._auto_schedule)
        bar1.addWidget(b)
        self.keep = QCheckBox("Keep dependants after predecessors")
        self.keep.setToolTip("When a task moves or gets longer, push the tasks that depend on it.")
        self.keep.toggled.connect(lambda on: project.set_settings(auto_shift=on))
        bar1.addWidget(self.keep)
        bar1.addSpacing(14)
        self.to_flow = QPushButton("Build flowchart from Gantt tasks")
        self.to_flow.setToolTip("Lay out every Gantt-only task as linked boxes on the flowchart")
        self.to_flow.clicked.connect(self._place_all)
        bar1.addWidget(self.to_flow)
        bar1.addStretch()
        self.hl_key = QLabel()
        self.hl_key.setStyleSheet("background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;"
                                  " padding: 2px 8px; color: #374151;")
        self.hl_key.hide()
        bar1.addWidget(self.hl_key)
        self.hl_clear = QPushButton("Clear highlight")
        self.hl_clear.setToolTip("Esc")
        self.hl_clear.clicked.connect(self.clear_highlight_requested.emit)
        self.hl_clear.hide()
        bar1.addWidget(self.hl_clear)

        # toolbar, row 2: timeline -------------------------------------------
        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel("Timeline from"))
        self.range_from = QDateEdit()
        self.range_to = QDateEdit()
        for ed in (self.range_from, self.range_to):
            ed.setCalendarPopup(True)
            ed.setDisplayFormat("d MMM yyyy")
            ed.setDateRange(QDate(1990, 1, 1), QDate(2200, 12, 31))
        bar2.addWidget(self.range_from)
        bar2.addWidget(QLabel("to"))
        bar2.addWidget(self.range_to)
        self._range_timer = QTimer(self, singleShot=True, interval=350)
        self._range_timer.timeout.connect(self._apply_range)
        self.range_from.dateChanged.connect(lambda _: self._loading or self._range_timer.start())
        self.range_to.dateChanged.connect(lambda _: self._loading or self._range_timer.start())
        self.fit = QPushButton("Fit to tasks")
        self.fit.setToolTip("Let the timeline follow the tasks automatically")
        self.fit.clicked.connect(lambda: project.set_settings(undoable=False, gantt_start=None,
                                                              gantt_end=None))
        bar2.addWidget(self.fit)
        # one month at a time, fitted to the width
        bar2.addSpacing(8)
        for text, tip, k in [("◀", "Previous month", -1), ("Month", "Show this month, fitted to "
                                                            "the width", 0), ("▶", "Next month", 1)]:
            b = QPushButton(text)
            b.setToolTip(tip)
            if text != "Month":
                b.setFixedWidth(30)
            b.clicked.connect(lambda _=False, k=k: self.month_step(k))
            bar2.addWidget(b)
        bar2.addSpacing(14)
        bar2.addWidget(QLabel("Zoom"))
        self.zoom = QComboBox()
        for name, w in ZOOMS:
            self.zoom.addItem(name, w)
        self.zoom.setPlaceholderText("Custom")      # e.g. a month fitted to the width
        self.zoom.activated.connect(
            lambda _: project.set_settings(undoable=False, gantt_day_width=self.zoom.currentData()))
        bar2.addWidget(self.zoom)
        bar2.addWidget(QLabel("Colour by"))
        self.color_by = QComboBox()
        self.color_by.addItem("Box colour", "box")
        self.color_by.addItem("Person", "person")
        self.color_by.activated.connect(
            lambda _: project.set_settings(undoable=False, gantt_color_by=self.color_by.currentData()))
        bar2.addWidget(self.color_by)
        bar2.addSpacing(10)
        bar2.addWidget(QLabel("Text"))
        smaller = QPushButton("A−")
        smaller.setToolTip("Gantt text 5% smaller (Ctrl+Shift+−)")
        smaller.setAutoRepeat(True)
        smaller.setFixedWidth(34)
        smaller.clicked.connect(lambda: self.text_step(-1))
        bar2.addWidget(smaller)
        self.text_size = QComboBox()
        for sc in TEXT_SCALES:
            self.text_size.addItem(f"{round(sc * 100)}%", sc)
        self.text_size.setToolTip("Gantt text size – make it bigger for presenting on a screen.\n"
                                  "Ctrl+wheel over the table, or Ctrl+Shift+= / Ctrl+Shift+−")
        self.text_size.activated.connect(lambda _: self.set_text_size(self.text_size.currentData()))
        bar2.addWidget(self.text_size)
        bigger = QPushButton("A+")
        bigger.setToolTip("Gantt text 5% bigger (Ctrl+Shift+=)")
        bigger.setAutoRepeat(True)
        bigger.setFixedWidth(34)
        bigger.clicked.connect(lambda: self.text_step(1))
        bar2.addWidget(bigger)
        b = QPushButton("Today")
        b.clicked.connect(self.scroll_to_today)
        bar2.addWidget(b)
        b = QPushButton("People…")
        b.clicked.connect(lambda: PeopleDialog(project, self).exec())
        bar2.addWidget(b)
        bar2.addStretch()
        self.status = QLabel()
        self.status.setStyleSheet("color: #B45309;")
        # long warnings must never force the window wider – they just get cut off
        # (the full text is in the tooltip)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setMinimumWidth(40)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bar2.addWidget(self.status, 3)

        # table + chart -----------------------------------------------------
        self.model = GanttTableModel(project)
        self.table = GanttTable(self)
        self.table.setModel(self.model)
        self.table.setItemDelegate(GanttDelegate(self.table))
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.horizontalHeader().setStretchLastSection(False)
        self._base_font = QFont(self.table.font())
        if self._base_font.pointSizeF() <= 0:
            self._base_font.setPointSizeF(9)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                                   QAbstractItemView.AnyKeyPressed)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.doubleClicked.connect(self._table_double_clicked)
        self.table.clicked.connect(self._table_clicked)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)

        self.chart = GanttChart(project)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.chart)
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.scroll.setStyleSheet("QScrollArea { background: white; }")
        self.chart.clicked.connect(self.select_node)
        self.chart.activated.connect(self._activate)
        self.chart.zoom_step.connect(self._zoom_step)
        self.chart.text_step.connect(self.text_step)
        self.chart.menu_requested.connect(self._chart_menu)
        self.chart.reorder_requested.connect(self._chart_reorder)
        self.chart.link_menu_requested.connect(self._link_menu)
        self.chart.band_selected.connect(self._select_rows)
        self.chart.escape_pressed.connect(self.clear_highlight_requested.emit)
        self.chart.delete_link_requested.connect(self.delete_link)

        vbar_chart = self.scroll.verticalScrollBar()
        vbar_table = self.table.verticalScrollBar()
        vbar_chart.valueChanged.connect(self._chart_scrolled)
        vbar_table.valueChanged.connect(lambda v: vbar_chart.setValue(v))

        split = QSplitter()
        split.addWidget(self.table)
        split.addWidget(self.scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([780, 900])

        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 0)
        v.addLayout(bar1)
        v.addLayout(bar2)
        v.addWidget(split, 1)

        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self.refresh)
        project.changed.connect(self._timer.start)
        self.refresh()
        QTimer.singleShot(0, self.scroll_to_today)

    def set_visible(self, ids):
        """Show only these tasks (None = all), for search and filters."""
        ids = None if ids is None else set(ids)
        if ids != self.visible:
            self.visible = ids
            self.refresh()

    # -------------------------------------------------------------- update
    def refresh(self):
        s = self.project.settings
        self._apply_text_scale(s.gantt_text_scale)
        self._loading = True
        try:
            self._sync_text_combo(s.gantt_text_scale)
            self.keep.setChecked(s.auto_shift)
            self.zoom.setCurrentIndex(self.zoom.findData(s.gantt_day_width))
            self.color_by.setCurrentIndex(max(0, self.color_by.findData(s.gantt_color_by)))
            self.layout_ = L = build_layout(self.project, s.gantt_day_width,
                                            visible=getattr(self, "visible", None))
            self.range_from.setDate(to_qdate(L.first))
            self.range_to.setDate(to_qdate(L.last))
            fixed = bool(s.gantt_start or s.gantt_end)
            self.fit.setEnabled(fixed)
            self.range_from.setToolTip("Fixed" if s.gantt_start else "Automatic – change to fix it")
        finally:
            self._loading = False

        keep_sel = set(self.selected_task_ids())
        self.model.set_layout(L)
        self.chart.selected = {i for i in self.chart.selected if i in self.project.nodes}
        self.chart.set_layout(L, s.gantt_color_by)
        if keep_sel and not self.selected_task_ids():
            self._select_rows(keep_sel)

        self.to_flow.setEnabled(any(not self.project.nodes[i].on_flow for i in self.project.task_ids()))
        msgs = []
        if L.conflicts:
            msgs.append(f"⧉ {len(L.conflicts)} overlap(s) with a task they follow")
        if L.ignored:
            names = [one_line(self.project.nodes[d].text)[:20] for _, d in L.ignored]
            msgs.append("⟲ loop ignored at: " + ", ".join(names))
        if L.outside:
            msgs.append(f"{L.outside} task(s) outside the timeline")
        if L.late:
            msgs.append(f"⚠ {len(L.late)} task(s) will miss their due date")
        past = self.project.past_target()
        if past:
            msgs.append(f"⚠ {len(past)} task(s) finish after the target date")
        unscheduled = sum(1 for i in self.project.task_ids() if not self.project.nodes[i].start)
        if unscheduled:
            msgs.append(f"{unscheduled} unscheduled")
        self.status.setText("   ".join(msgs))
        self.status.setToolTip("\n".join(msgs))

    def _apply_range(self):
        a, b = from_qdate(self.range_from.date()), from_qdate(self.range_to.date())
        if b < a:
            a, b = b, a
        self.project.set_settings(undoable=False, gantt_start=a.isoformat(), gantt_end=b.isoformat())

    def _chart_scrolled(self, v):
        self.table.verticalScrollBar().setValue(v)
        self.chart.header_y = v
        self.chart.update()

    # ------------------------------------------------------------ text size
    def set_text_size(self, scale: float):
        scale = max(TEXT_MIN, min(TEXT_MAX, round(scale, 2)))
        self.project.set_settings(undoable=False, gantt_text_scale=scale)

    def text_step(self, step: int):
        """A− / A+: to the next 5% mark (e.g. 100% -> 105%, 112% -> 110%)."""
        pct = round(self.project.settings.gantt_text_scale * 100, 1)
        unit = TEXT_STEP * 100
        if step > 0:
            nxt = (int(pct // unit) + 1) * unit
        else:
            nxt = (int(-(-pct // unit)) - 1) * unit
        self.set_text_size(nxt / 100)

    def _sync_text_combo(self, scale: float):
        """Show the current size in the list, adding it if it isn't a preset."""
        values = sorted({round(v, 2) for v in TEXT_SCALES} | {round(scale, 2)})
        if [self.text_size.itemData(i) for i in range(self.text_size.count())] != values:
            self.text_size.clear()
            for v in values:
                self.text_size.addItem(f"{round(v * 100)}%", v)
        self.text_size.setCurrentIndex(self.text_size.findData(round(scale, 2)))

    def _apply_text_scale(self, scale: float):
        """Resize the table and chart text, rows and headers."""
        set_text_scale(scale)
        if getattr(self, "_applied_scale", None) == scale:
            return
        self._applied_scale = scale
        f = QFont(self._base_font)
        f.setPointSizeF(self._base_font.pointSizeF() * scale)
        self.table.setFont(f)
        self.table.horizontalHeader().setFont(f)
        self.table.verticalHeader().setDefaultSectionSize(ROW_H)
        self.table.horizontalHeader().setFixedHeight(HEADER_H)
        for c, w in BASE_COL_WIDTHS.items():
            self.table.setColumnWidth(c, round(w * scale))
        self.table.setIconSize(QSize(round(10 * scale), round(10 * scale)))

    def _zoom_step(self, step):
        w = self.project.settings.gantt_day_width
        w = max(MIN_DAY_W, min(MAX_DAY_W, round(w * (1.25 if step > 0 else 0.8), 2)))
        self.project.set_settings(undoable=False, gantt_day_width=w)

    def shown_month(self) -> date | None:
        """The month on show, if the timeline is set to exactly one month."""
        s = self.project.settings
        a, b = _parse(s.gantt_start), _parse(s.gantt_end)
        if a and b and a.day == 1 and month_bounds(a) == (a, b):
            return a
        return None

    def month_step(self, k: int):
        """k = 0: this month (or keep the one on show); ±1: previous / next month."""
        cur = self.shown_month()
        if cur is None:
            first = date.today().replace(day=1) if k == 0 else add_months(date.today(), k)
        else:
            first = add_months(cur, k)
        self.show_month(first)

    def show_month(self, first: date):
        first, last = month_bounds(first)
        days = (last - first).days + 1
        width = max(200, self.scroll.viewport().width() - 6)
        day_w = max(MIN_DAY_W, min(MAX_DAY_W, round(width / days, 2)))
        self.project.set_settings(undoable=False, gantt_start=first.isoformat(),
                                  gantt_end=last.isoformat(), gantt_day_width=day_w)
        self.message.emit(f"Showing {first:%B %Y}. Fit to tasks goes back to the whole job.")

    def scroll_to_today(self):
        if self.layout_:
            x = self.layout_.x(date.today()) - 7 * self.layout_.day_w
            self.scroll.horizontalScrollBar().setValue(int(max(0, x)))

    # ----------------------------------------------------------- selection
    def selected_task_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.rows[r][1] for r in rows
                if r < len(self.model.rows) and self.model.rows[r][0] == "t"]

    def _select_rows(self, nids):
        try:
            self._select_rows_now(nids)
        except RuntimeError:      # table already gone (window closing)
            pass

    def _select_rows_now(self, nids):
        sm = self.table.selectionModel()
        sm.clearSelection()
        first = None
        for r, (k, i) in enumerate(self.model.rows):
            if k == "t" and i in nids:
                sm.select(self.model.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
                first = first if first is not None else r
        if first is not None:   # move the cursor there without collapsing a multi-selection
            sm.setCurrentIndex(self.model.index(first, C_TASK), QItemSelectionModel.NoUpdate)

    def select_node(self, nid: int, additive: bool = False):
        """Called from the flowchart or a bar click.  additive (Shift/Ctrl
        click on a bar) adds the row to the selection, or removes it."""
        if self.layout_ is None:
            return
        if additive:
            ids = set(self.selected_task_ids())
            ids ^= {nid}
            self._select_rows(ids)
            return
        n = self.project.nodes.get(nid)
        if n and n.section in self.project.sections and self.project.sections[n.section].collapsed:
            return
        self._select_rows({nid})

    def _selection_changed(self, *_):
        self.chart.selected = set(self.selected_task_ids())
        self.chart.update()

    def _activate(self, nid):
        if self.project.nodes[nid].on_flow:
            self.show_on_flowchart.emit(nid)
        else:
            self.message.emit("That task isn't on the flowchart yet – right-click it and "
                              "choose 'Put on flowchart'.")

    # ------------------------------------------------------------- actions
    def add_task(self, section=..., start=None):
        """Add a Gantt-only task under the selected row (same section)."""
        p = self.project
        sel = self.selected_task_ids()
        if section is ...:
            section = None
            cur = self.table.currentIndex()
            if cur.isValid() and cur.row() < len(self.model.rows):
                k, i = self.model.rows[cur.row()]
                section = i if k == "s" else p.nodes[i].section
        if start is None:
            ref = p.nodes[sel[-1]] if sel else None
            start = (p.calendar().day_after(p.end_date(ref.id)) if ref and ref.start
                     else p.calendar().next_workday(date.today()))
        with p.batch():
            if section in p.sections and p.sections[section].collapsed:
                p.update_section(section, undoable=False, collapsed=False)
            node = p.add_task("New task", section=section, start=start)
        self.refresh()
        self._select_rows({node.id})
        r = self.layout_.rows.index(("t", node.id))
        QTimer.singleShot(0, lambda: self.table.edit(self.model.index(r, C_TASK)))
        return node

    def new_section(self, node_ids=None):
        name, ok = QInputDialog.getText(self, "New section", "Section name:")
        if not ok or not name.strip():
            return None
        ids = self.selected_task_ids() if node_ids is None else node_ids
        return self.project.add_section(name, node_ids=ids)

    def move_to_section(self, node_ids, sid):
        self.project.update_many({i: {"section": sid} for i in node_ids})

    # ------------------------------------------------ connection highlight
    def set_highlight(self, h):
        """Show the highlight started on either page (shared with the flowchart)."""
        self.chart.highlight = h
        self.model.highlight = h
        self.chart.update()
        self.table.viewport().update()
        if h:
            dot = HL_IN if h.get("frame") else HL_ORIGIN
            parts = [f"<span style='color:{dot.name()}'>●</span> "
                     + ("inside " if h.get("frame") else f"#{h['origin']} ")
                     + one_line(self.project.nodes[h['origin']].text)[:30]
                     if h["origin"] in self.project.nodes else ""]
            if h["up"]:
                parts.append(f"<span style='color:{HL_UP.name()}'>●</span> upstream {len(h['up'])}")
            if h["down"]:
                parts.append(f"<span style='color:{HL_DOWN.name()}'>●</span> downstream {len(h['down'])}")
            self.hl_key.setText("&nbsp;&nbsp;".join(x for x in parts if x))
        self.hl_key.setVisible(bool(h))
        self.hl_clear.setVisible(bool(h))

    def _highlight_menu(self, m, nid):
        hl = m.addMenu("Highlight connections")
        req = self.highlight_requested.emit
        hl.addAction("Both ways – upstream orange, downstream green",
                     lambda: req(nid, True, True, False, False))
        hl.addAction("Downstream – what this leads to", lambda: req(nid, False, True, False, False))
        hl.addAction("Upstream – what leads to this", lambda: req(nid, True, False, False, False))
        hl.addSeparator()
        hl.addAction("Direct links only (one link away)", lambda: req(nid, True, True, True, False))
        hl.addAction("Both ways, following loop / drawing-only arrows too",
                     lambda: req(nid, True, True, False, True))
        if self.chart.highlight:
            m.addAction("Clear highlight\tEsc", self.clear_highlight_requested.emit)

    # ---------------------------------------------------------------- links
    def delete_link(self, src: int, dst: int):
        p = self.project
        if p.delete_link(src, dst):
            name = lambda i: one_line(p.nodes[i].text)[:40] if i in p.nodes else f"#{i}"
            self.message.emit(f"Deleted the link “{name(src)}” → “{name(dst)}” (its arrow on the "
                              "flowchart too). Ctrl+Z to undo.")
        self.chart.update()

    def _link_menu(self, src, dst, gpos):
        p = self.project
        e = next((x for x in p.edges.values() if x.src == src and x.dst == dst), None)
        name = lambda i: one_line(p.nodes[i].text)[:40]
        m = QMenu(self)
        title = m.addAction(f"#{src} {name(src)}  →  #{dst} {name(dst)}")
        title.setEnabled(False)
        m.addSeparator()
        m.addAction("Delete link\tDel", lambda: self.delete_link(src, dst))
        if e is not None:
            a1 = m.addAction("Sequential – starts after it finishes",
                             lambda: p.set_link_kind(src, dst, "seq"))
            a2 = m.addAction("Parallel – can run at the same time",
                             lambda: p.set_link_kind(src, dst, "par"))
            for a, k in ((a1, "seq"), (a2, "par")):
                a.setCheckable(True)
                a.setChecked(e.link == k)
        if (src, dst) in (self.layout_.conflicts if self.layout_ else set()):
            m.addAction("Remove overlap", lambda: self._remove_overlap([dst]))
        m.addSeparator()
        m.addAction("Select both tasks", lambda: self._select_rows({src, dst}))
        m.exec(gpos)
        self.chart.selected_link = None
        self.chart.update()

    def _remove_overlap(self, ids):
        self.project.remove_overlap(ids)
        self.message.emit("Overlap removed – the task now starts after the one it follows.")

    def _place_all(self):
        ids = [i for i in self.project.task_ids() if not self.project.nodes[i].on_flow]
        if ids:
            self.place_on_flowchart.emit(ids)

    def delete_key(self, idx) -> bool:
        kind, rid = self.model.rows[idx.row()]
        c = idx.column()
        p = self.project
        if kind == "s":
            p.delete_section(rid)
            self.message.emit("Section removed – its tasks are kept (Ctrl+Z to undo).")
            return True
        ids = self.selected_task_ids() or [rid]
        if c in (C_START, C_END):
            p.update_many({i: {"start": None} for i in ids})
        elif c == C_PEOPLE:
            p.update_many({i: {"people": []} for i in ids})
        elif c == C_DUE:
            p.update_many({i: {"deadline": None} for i in ids})
        elif c == C_DEPS:
            with p.batch():
                for i in ids:
                    self.model.set_predecessors(i, "")
        elif c in (C_ID, C_TASK):
            self.delete_tasks(ids)
        else:
            return False
        return True

    def delete_tasks(self, ids):
        """Gantt-only tasks are deleted; flowchart boxes are just taken out of
        the Gantt (the box stays on the board)."""
        p = self.project
        gone = [i for i in ids if not p.nodes[i].on_flow]
        hide = [i for i in ids if p.nodes[i].on_flow]
        with p.batch():
            if gone:
                p.delete(gone)
            if hide:
                p.update_many({i: {"in_gantt": False} for i in hide})
        bits = []
        if gone:
            bits.append(f"deleted {len(gone)} task(s)")
        if hide:
            bits.append(f"took {len(hide)} flowchart box(es) out of the Gantt")
        self.message.emit(("; ".join(bits) + " (Ctrl+Z to undo)").capitalize())

    # --------------------------------------------------------------- menus
    def _table_menu(self, pos):
        idx = self.table.indexAt(pos)
        gpos = self.table.viewport().mapToGlobal(pos)
        if not idx.isValid():
            self._empty_menu(gpos)
            return
        kind, rid = self.model.rows[idx.row()]
        if kind == "s":
            self._section_menu(rid, gpos)
        else:
            ids = self.selected_task_ids()
            if rid not in ids:
                self._select_rows({rid})
                ids = [rid]
            self._task_menu(ids, gpos)

    def _chart_menu(self, kind, rid, gpos, day):
        if kind == "s":
            self._section_menu(rid, gpos)
        elif kind == "t":
            ids = self.selected_task_ids()
            if rid not in ids:
                self._select_rows({rid})
                ids = [rid]
            self._task_menu(ids, gpos, day)
        else:
            self._empty_menu(gpos, day)

    def _empty_menu(self, gpos, day=None):
        m = QMenu(self)
        m.addAction("Add task" + (f" starting {day:%a %d %b}" if day else ""),
                    lambda: self.add_task(section=None, start=day))
        m.addAction("New section…", lambda: self.new_section([]))
        m.exec(gpos)

    def _task_menu(self, ids, gpos, day=None):
        p = self.project
        nodes = [p.nodes[i] for i in ids]
        one = len(ids) == 1
        m = QMenu(self)
        m.addAction("Add task below", lambda: self.add_task())
        if one:
            self._highlight_menu(m, ids[0])
        elif self.chart.highlight:
            m.addAction("Clear highlight\tEsc", self.clear_highlight_requested.emit)
        # links into these tasks: sequential or parallel, and overlaps
        incoming = [e for e in p.edges.values()
                    if e.dst in ids and e.dependency and e.src in p.nodes and p.nodes[e.src].is_task]
        overlapped = [d for (s, d) in self.layout_.conflicts if d in ids] if self.layout_ else []
        if overlapped:
            m.addAction("Remove overlap (start after the task it follows)",
                        lambda: self._remove_overlap(ids))
            m.addAction("Allow it: make those links parallel (no flag)",
                        lambda: [p.set_link_kind(s, d, "par")
                                 for (s, d) in self.layout_.conflicts if d in ids])
        if incoming:
            links = m.addMenu("Links into this task" if one else "Links into these tasks")
            for e in incoming:
                name = one_line(p.nodes[e.src].text)[:40]
                sub = links.addMenu(f"from #{e.src} {name}")
                a1 = sub.addAction("Sequential – starts after it finishes",
                                   lambda e=e: p.set_link_kind(e.src, e.dst, "seq"))
                a2 = sub.addAction("Parallel – can run at the same time",
                                   lambda e=e: p.set_link_kind(e.src, e.dst, "par"))
                for a, k in ((a1, "seq"), (a2, "par")):
                    a.setCheckable(True)
                    a.setChecked(e.link == k)
                if e.link == "seq" and e.lag < 0:
                    sub.addSeparator()
                    sub.addAction(f"Overlap allowed: {-e.lag} working day(s) – remove",
                                  lambda e=e: p.remove_overlap([e.dst]))
                sub.addSeparator()
                sub.addAction("Delete this link", lambda e=e: self.delete_link(e.src, e.dst))
        outgoing = [e for e in p.edges.values()
                    if e.src in ids and e.dependency and e.dst in p.nodes and p.nodes[e.dst].is_task]
        if outgoing:
            links_out = m.addMenu("Links out of this task" if one else "Links out of these tasks")
            for e in outgoing:
                links_out.addAction(f"Delete link to #{e.dst} {one_line(p.nodes[e.dst].text)[:40]}",
                                    lambda e=e: self.delete_link(e.src, e.dst))
        m.addSeparator()
        order = m.addMenu("Move row")
        order.addAction("Up\tAlt+↑", lambda: self.nudge_rows(-1))
        order.addAction("Down\tAlt+↓", lambda: self.nudge_rows(1))
        order.addAction("To top of section", lambda: self._to_edge(ids, top=True))
        order.addAction("To bottom of section", lambda: self._to_edge(ids, top=False))
        order.addSeparator()
        order.addAction("Automatic order for this section (follow links)",
                        lambda: p.reset_row_order(p.nodes[ids[0]].section))
        order.addAction("Automatic order everywhere", lambda: p.reset_row_order())
        if day and one:
            m.addAction(f"Start on {day:%a %d %b}", lambda: p.update_node(ids[0], start=day))
        sub = m.addMenu("Move to section")
        for sec in p.ordered_sections():
            sub.addAction(swatch_icon(sec.color), sec.name,
                          lambda s=sec.id: self.move_to_section(ids, s))
        sub.addSeparator()
        sub.addAction("New section…", lambda: self.new_section(ids))
        sub.addAction("No section", lambda: self.move_to_section(ids, None))
        m.addSeparator()
        off = [n.id for n in nodes if not n.on_flow]
        on = [n.id for n in nodes if n.on_flow]
        if off:
            m.addAction(f"Put on flowchart ({len(off)})" if len(off) > 1 else "Put on flowchart",
                        lambda: self.place_on_flowchart.emit(off))
        if one and on:
            m.addAction("Show on flowchart", lambda: self.show_on_flowchart.emit(on[0]))
        if on:
            m.addAction("Take off flowchart (keep as Gantt task)",
                        lambda: p.update_many({i: {"on_flow": False} for i in on}))
        m.addSeparator()
        if day:
            m.addAction(f"Due by {day:%a %d %b}", lambda: p.update_many({i: {"deadline": day} for i in ids}))
        if any(n.deadline for n in nodes):
            m.addAction("Schedule to finish on the due date", lambda: p.schedule_to_due(ids))
            m.addAction("Clear due date", lambda: p.update_many({i: {"deadline": None} for i in ids}))
        if any(n.start for n in nodes):
            m.addAction("Unschedule", lambda: p.update_many({i: {"start": None} for i in ids}))
        if any(self.model.predecessors(i) for i in ids):
            m.addAction("Clear links into these tasks",
                        lambda: [self.model.set_predecessors(i, "") for i in ids])
        if off:
            m.addAction("Delete task" + ("s" if len(off) > 1 else ""), lambda: self.delete_tasks(off))
        if on:
            m.addAction("Remove from Gantt (keep the box)",
                        lambda: p.update_many({i: {"in_gantt": False} for i in on}))
        m.exec(gpos)

    def _section_menu(self, sid, gpos):
        p = self.project
        sec = p.sections[sid]
        m = QMenu(self)
        m.addAction("Expand" if sec.collapsed else "Collapse",
                    lambda: p.update_section(sid, undoable=False, collapsed=not sec.collapsed))
        m.addAction("Add task to this section", lambda: self.add_task(section=sid))
        m.addAction("Rename…", lambda: self._rename_section(sid))
        m.addAction("Colour…", lambda: self._colour_section(sid))
        m.addSeparator()
        m.addAction("Automatic row order in this section (follow links)",
                    lambda: p.reset_row_order(sid))
        m.addAction("Move section up", lambda: p.move_section(sid, -1))
        m.addAction("Move section down", lambda: p.move_section(sid, 1))
        members = [n.id for n in p.nodes.values() if n.section == sid and n.is_task and not n.on_flow]
        if members:
            m.addAction(f"Put this section's Gantt-only tasks on flowchart ({len(members)})",
                        lambda: self.place_on_flowchart.emit(members))
        m.addSeparator()
        m.addAction("Delete section (keep its tasks)", lambda: p.delete_section(sid))
        m.exec(gpos)

    def _rename_section(self, sid):
        sec = self.project.sections[sid]
        name, ok = QInputDialog.getText(self, "Rename section", "Section name:", text=sec.name)
        if ok and name.strip():
            self.project.update_section(sid, name=name.strip())

    def _colour_section(self, sid):
        c = QColorDialog.getColor(QColor(self.project.sections[sid].color), self)
        if c.isValid():
            self.project.update_section(sid, color=c.name().upper())

    def _table_clicked(self, idx):
        kind, rid = self.model.rows[idx.row()]
        if kind == "s" and idx.column() == C_ID:
            sec = self.project.sections[rid]
            self.project.update_section(rid, undoable=False, collapsed=not sec.collapsed)

    def _table_double_clicked(self, idx):
        kind, rid = self.model.rows[idx.row()]
        if kind == "t" and idx.column() == C_PEOPLE:
            dlg = PeoplePicker(self.project, self.project.nodes[rid].people, self)
            if dlg.exec():
                self.project.update_node(rid, people=dlg.selected())

    # ------------------------------------------------------- row shuffling
    def _group_at(self, index: int):
        """Which section a row inserted at `index` lands in, and the task it
        goes in front of (None = bottom of that section)."""
        rows = self.layout_.rows
        if index < len(rows) and rows[index][0] == "t":
            return self.project.nodes[rows[index][1]].section, rows[index][1]
        # in front of a section header (or at the very end): bottom of the group above
        k = index - 1
        if k < 0:
            return None, (rows[0][1] if rows and rows[0][0] == "t" else None)
        kind, rid = rows[k]
        return (rid if kind == "s" else self.project.nodes[rid].section), None

    def move_rows(self, row_indexes: list[int], index: int):
        """Drop handler: put the given table rows in front of row `index`."""
        rows = self.layout_.rows
        picked = [rows[r] for r in row_indexes if r < len(rows)]
        tasks = [i for k, i in picked if k == "t"]
        sections = [i for k, i in picked if k == "s"]
        if tasks:
            section, before = self._group_at(index)
            if before in tasks:
                return
            self.project.place_tasks(tasks, section, before)
            self._select_rows(set(tasks))
        elif sections:
            # dragging a section header moves the whole section
            headers = [i for k, i in rows[:index] if k == "s" and i not in sections]
            order = [s.id for s in self.project.ordered_sections() if s.id not in sections]
            pos = order.index(headers[-1]) + 1 if headers else 0
            order[pos:pos] = sections
            with self.project.batch():
                for k, sid in enumerate(order):
                    self.project.update_section(sid, order=float(k + 1))

    def _chart_reorder(self, nid, index):
        ids = self.selected_task_ids()
        if nid not in ids:
            ids = [nid]
        rows = self.layout_.rows
        self.move_rows([rows.index(("t", i)) for i in ids if ("t", i) in rows], index)

    def nudge_rows(self, step: int):
        """Alt+Up / Alt+Down: move the selected tasks one row (into the
        neighbouring section at a section boundary)."""
        ids = self.selected_task_ids()
        if not ids or self.layout_ is None:
            return
        rows = self.layout_.rows
        idx = sorted(rows.index(("t", i)) for i in ids if ("t", i) in rows)
        if not idx:
            return
        target = idx[0] - 1 if step < 0 else idx[-1] + 2
        if target < 0 or target > len(rows):
            return
        self.move_rows(idx, target)

    def _to_edge(self, ids, top: bool):
        p = self.project
        section = p.nodes[ids[0]].section
        group = p.gantt_groups().get(section, [])
        first = next((t for t in group if t not in ids), None) if top else None
        p.place_tasks(ids, section, first)

    def _auto_schedule(self):
        n = self.project.auto_schedule()
        self.message.emit(f"Auto-schedule moved {n} task(s)." if n else
                          "Auto-schedule: everything is already in order.")


__all__ = ["GanttPage", "GanttPainter", "GanttLayout", "build_layout", "NAMES_W", "one_line"]
