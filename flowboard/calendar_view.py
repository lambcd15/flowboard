"""Calendar month view for the Tasks page (like Planner's Schedule).

A month grid, Monday first.  Scheduled tasks are bars from their start to
their finish (working days, as in the Gantt).  Tasks with only a due date
show as a small "Due" chip on that day.

    click a bar              select the task (details on the right)
    drag a bar to a day      move the task (keeps its length)
    drag a Due chip          change the due date
    double-click a day       add a task starting that day
    click "+3 more"          list everything on that day
    ◀  ▶  Today              change month   (also PgUp / PgDn, wheel with Ctrl)
"""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .canvas import DONE_C, px_font
from .months import add_months, month_grid, week_lanes

HEAD_H = 26          # weekday names
DAY_NUM_H = 20       # the day number at the top of each cell
LANE_H = 19
BAR_PAD = 2
GRID = QColor("#E5E7EB")
WEEKEND = QColor("#F9FAFB")
OTHER_MONTH = QColor("#9CA3AF")
TODAY = QColor("#2563EB")
LATE = QColor("#DC2626")


def bar_color(project, n) -> QColor:
    if n.color.upper() not in ("#FFFFFF", "#FFF"):
        return QColor(n.color).darker(112)
    sec = project.sections.get(n.section)
    return QColor(sec.color).lighter(170) if sec else QColor("#DBEAFE")


class MonthGrid(QWidget):
    """The painted month: day cells with task bars."""

    task_clicked = Signal(int, bool)         # id, add to selection (Shift/Ctrl)
    add_task_on = Signal(object)             # date
    message = Signal(str)

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.project = page.project
        self.month = date.today().replace(day=1)
        self.selected: set[int] = set()
        self._hits: list[tuple[QRectF, int, str]] = []        # (rect, task id, "bar"/"due")
        self._more: list[tuple[QRectF, date]] = []
        self._drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(560, 420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)

    # ------------------------------------------------------------ geometry
    def weeks(self) -> list[list[date]]:
        return month_grid(self.month.year, self.month.month)

    def cell_rect(self, row: int, col: int) -> QRectF:
        w = self.width() / 7
        h = (self.height() - HEAD_H) / 6
        return QRectF(col * w, HEAD_H + row * h, w, h)

    def day_at(self, pos: QPointF) -> date | None:
        if pos.y() < HEAD_H:
            return None
        col = min(6, max(0, int(pos.x() // (self.width() / 7))))
        row = min(5, max(0, int((pos.y() - HEAD_H) // ((self.height() - HEAD_H) / 6))))
        return self.weeks()[row][col]

    def spans(self, ids):
        """[(id, first, last, kind)] for the tasks to show."""
        p = self.project
        out = []
        for i in ids:
            n = p.nodes.get(i)
            if n is None:
                continue
            if n.start:
                start = p.calendar().next_workday(n.start)
                out.append((i, start, p.end_date(i) or start, "bar"))
            elif n.deadline:
                out.append((i, n.deadline, n.deadline, "due"))
        return out

    # ---------------------------------------------------------------- paint
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        proj = self.project
        today = date.today()
        hol = set(proj.settings.holidays)
        skip_we = proj.settings.skip_weekends
        f = px_font(10)
        bold = px_font(10, bold=True)
        fm = QFontMetricsF(f)
        w = self.width() / 7
        for c, name in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
            p.setFont(bold)
            p.setPen(QColor("#4B5563"))
            p.drawText(QRectF(c * w, 0, w, HEAD_H), Qt.AlignCenter, name)
        weeks = self.weeks()
        spans = self.spans(self.page.task_ids())
        by_id = {s[0]: s for s in spans}
        self._hits, self._more = [], []
        for r, week in enumerate(weeks):
            for c, d in enumerate(week):
                cell = self.cell_rect(r, c)
                off = (skip_we and d.weekday() >= 5) or d.isoformat() in hol
                p.setPen(QPen(GRID, 1))
                p.setBrush(WEEKEND if off else QColor("white"))
                p.drawRect(cell)
                p.setFont(bold if d == today else f)
                num = QRectF(cell.left() + 4, cell.top() + 2, cell.width() - 8, DAY_NUM_H - 2)
                if d == today:
                    p.setPen(Qt.NoPen)
                    p.setBrush(TODAY)
                    p.drawEllipse(QRectF(num.left() - 2, num.top(), 22, 18))
                    p.setPen(QColor("white"))
                    p.drawText(QRectF(num.left() - 2, num.top(), 22, 18), Qt.AlignCenter, str(d.day))
                else:
                    p.setPen(QColor("#111827") if d.month == self.month.month else OTHER_MONTH)
                    label = d.strftime("%d %b") if d.day == 1 else str(d.day)
                    p.drawText(num, Qt.AlignLeft | Qt.AlignVCenter, label.lstrip("0"))
            # bars for this week
            cell0 = self.cell_rect(r, 0)
            room = int((cell0.height() - DAY_NUM_H - 4) // LANE_H)
            hidden: dict[int, int] = {}
            laid = week_lanes([(s[0], s[1], s[2]) for s in spans], week)
            # if everything doesn't fit, the bottom line of each cell says "+N more"
            shown_lanes = room if all(lane < room for _, lane, _, _ in laid) else max(0, room - 1)
            for nid, lane, c0, c1 in laid:
                if lane >= shown_lanes:
                    for c in range(c0, c1 + 1):
                        hidden[c] = hidden.get(c, 0) + 1
                    continue
                kind = by_id[nid][3]
                n = proj.nodes[nid]
                x0 = self.cell_rect(r, c0).left() + BAR_PAD
                x1 = self.cell_rect(r, c1).right() - BAR_PAD
                y = cell0.top() + DAY_NUM_H + lane * LANE_H
                rect = QRectF(x0, y, max(10.0, x1 - x0), LANE_H - 3)
                if kind == "due":
                    rect.setWidth(min(rect.width(), max(60.0, fm.horizontalAdvance(n.text[:24]) + 34)))
                self._paint_bar(p, rect, n, kind, nid in self.selected,
                                starts_here=by_id[nid][1] >= week[0], ends_here=by_id[nid][2] <= week[-1])
                self._hits.append((rect, nid, kind))
            for c, k in hidden.items():
                cell = self.cell_rect(r, c)
                rect = QRectF(cell.left() + 4, cell.bottom() - LANE_H, cell.width() - 8, LANE_H - 3)
                p.setFont(px_font(9, bold=True))
                p.setPen(TODAY)
                p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, f"+{k} more")
                self._more.append((rect, week[c]))
        if self._drag and self._drag.get("to"):
            d = self._drag["to"]
            for r, week in enumerate(weeks):
                if d in week:
                    cell = self.cell_rect(r, week.index(d))
                    p.setPen(QPen(TODAY, 2, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(cell.adjusted(2, 2, -2, -2))
        p.end()

    def _paint_bar(self, p, rect, n, kind, selected, starts_here=True, ends_here=True):
        proj = self.project
        late = bool(n.deadline and not n.done and n.deadline < date.today())
        if kind == "due":
            fill = QColor("#FEF3C7") if not late else QColor("#FEE2E2")
            border = QColor("#D97706") if not late else LATE
        else:
            fill = bar_color(proj, n)
            border = fill.darker(140)
        if n.done:
            fill = QColor("#E5E7EB")
            border = QColor("#9CA3AF")
        p.setPen(QPen(TODAY if selected else border, 2 if selected else 1))
        p.setBrush(fill)
        radius = 4
        p.drawRoundedRect(rect, radius, radius)
        x = rect.left() + 4
        if n.done:
            p.setPen(Qt.NoPen)
            p.setBrush(DONE_C)
            p.drawEllipse(QRectF(x, rect.center().y() - 5, 10, 10))
            x += 13
        elif kind == "due":
            p.setFont(px_font(8, bold=True))
            p.setPen(border)
            p.drawText(QRectF(x, rect.top(), 26, rect.height()), Qt.AlignVCenter | Qt.AlignLeft, "Due")
            x += 26
        f = px_font(9)
        f.setStrikeOut(n.done)
        p.setFont(f)
        p.setPen(QColor("#374151") if not n.done else QColor("#6B7280"))
        text = (" ".join(n.text.split()) or "(untitled)") if starts_here else "… " + " ".join(n.text.split())
        tr = QRectF(x, rect.top(), rect.right() - x - 3, rect.height())
        p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetricsF(f).elidedText(text, Qt.ElideRight, tr.width()))

    # ---------------------------------------------------------------- mouse
    def hit(self, pos: QPointF):
        for rect, nid, kind in reversed(self._hits):
            if rect.contains(pos):
                return nid, kind
        return None

    def mousePressEvent(self, e):
        pos = QPointF(e.position())
        if e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        for rect, d in self._more:
            if rect.contains(pos):
                self._day_menu(d, e.globalPosition().toPoint())
                return
        h = self.hit(pos)
        if h:
            nid, kind = h
            self.task_clicked.emit(nid, bool(e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)))
            day = self.day_at(pos)
            n = self.project.nodes[nid]
            anchor = (n.start or n.deadline) if kind == "bar" else n.deadline
            self._drag = {"id": nid, "kind": kind, "from": day,
                          "offset": (day - self.project.calendar().next_workday(anchor)).days
                          if kind == "bar" and day and anchor else 0, "to": None}
        else:
            self.task_clicked.emit(-1, False)
        self.update()

    def mouseMoveEvent(self, e):
        pos = QPointF(e.position())
        if self._drag:
            d = self.day_at(pos)
            if d != self._drag.get("to"):
                self._drag["to"] = d if d != self._drag["from"] else None
                self.update()
            return
        h = self.hit(pos)
        self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
        if h:
            n = self.project.nodes[h[0]]
            bits = [" ".join(n.text.split())]
            if n.start:
                bits.append(f"{n.start:%a %d %b} → {self.project.end_date(n.id):%a %d %b}")
            if n.deadline:
                bits.append(f"Due {n.deadline:%a %d %b}")
            people = ", ".join(self.project.person_names(n.people))
            if people:
                bits.append(people)
            self.setToolTip("\n".join(bits) + "\nDrag to another day to move it")
        else:
            self.setToolTip("Double-click a day to add a task starting then")

    def mouseReleaseEvent(self, e):
        drag, self._drag = self._drag, None
        if drag and drag.get("to"):
            self.drop(drag["id"], drag["kind"], drag["to"], drag.get("offset", 0))
        self.update()

    def drop(self, nid, kind, day: date, offset=0):
        """Move a task's bar (or due chip) to `day`."""
        p = self.project
        if kind == "due":
            p.update_node(nid, deadline=day)
            return
        cal = p.calendar()
        new = cal.next_workday(day - timedelta(days=offset))
        p.update_node(nid, start=new)
        if new != day - timedelta(days=offset):
            self.message.emit(f"Moved to the next working day, {new:%a %d %b}.")

    def mouseDoubleClickEvent(self, e):
        pos = QPointF(e.position())
        if self.hit(pos):
            return
        d = self.day_at(pos)
        if d:
            self.add_task_on.emit(d)

    def _day_menu(self, d: date, where):
        m = QMenu(self)
        m.addSection(f"{d:%A %d %B}")
        for nid, s, e, kind in self.spans(self.page.task_ids()):
            if s <= d <= e:
                n = self.project.nodes[nid]
                a = m.addAction(("✓ " if n.done else "") + " ".join(n.text.split()))
                a.triggered.connect(lambda _=False, i=nid: self.task_clicked.emit(i, False))
        m.exec(where)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.page.calendar.step(-1 if e.angleDelta().y() > 0 else 1)
            return
        super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_PageUp, Qt.Key_PageDown):
            self.page.calendar.step(-1 if e.key() == Qt.Key_PageUp else 1)
            return
        super().keyPressEvent(e)


class CalendarView(QWidget):
    """Month heading with ◀ ▶ Today, over the month grid."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        prev = QPushButton("◀")
        prev.setFixedWidth(34)
        prev.setToolTip("Previous month (PgUp)")
        prev.clicked.connect(lambda: self.step(-1))
        nxt = QPushButton("▶")
        nxt.setFixedWidth(34)
        nxt.setToolTip("Next month (PgDn)")
        nxt.clicked.connect(lambda: self.step(1))
        today = QPushButton("Today")
        today.clicked.connect(self.go_today)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.unscheduled = QLabel()
        self.unscheduled.setStyleSheet("color: #6B7280;")
        for w in (prev, nxt, today):
            top.addWidget(w)
        top.addSpacing(10)
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.unscheduled)
        v.addLayout(top)
        self.grid = MonthGrid(page)
        v.addWidget(self.grid, 1)
        self.refresh()

    def step(self, k: int):
        self.grid.month = add_months(self.grid.month, k)
        self.refresh()

    def go_today(self):
        self.grid.month = date.today().replace(day=1)
        self.refresh()

    def show_month(self, d: date):
        self.grid.month = d.replace(day=1)
        self.refresh()

    def refresh(self):
        self.title.setText(self.grid.month.strftime("%B %Y"))
        ids = self.page.task_ids()
        p = self.page.project
        none = sum(1 for i in ids if not p.nodes[i].start and not p.nodes[i].deadline)
        self.unscheduled.setText(f"{none} task(s) with no dates (see List or Board)" if none else "")
        self.grid.selected = set(self.page.selected)
        self.grid.update()
