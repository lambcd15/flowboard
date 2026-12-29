"""Sprints on the Tasks page: plan, start and complete sprints, with a
burndown chart for the selected sprint and velocity across past sprints.

    + Sprint        a new two-week sprint after the last one
    Start           make it the active sprint
    Complete…       close it; unfinished tasks move to the next sprint or the backlog
    Show its tasks  filter every page to the sprint's tasks

Tasks join a sprint from the board (Group by Sprint, then drag), or from a
task's details pane.  "Work" is counted in working days (a task's duration)
or in tasks; pick which under the chart.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout,
                               QWidget)

from .canvas import px_font
from .model import SPRINT_STATES, Project
from .tracking import dot_icon

BLUE = QColor("#2563EB")
GREY = QColor("#9CA3AF")
STATE_COLORS = {"planned": "#9CA3AF", "active": "#2563EB", "closed": "#16A34A"}
MEASURES = {"days": "Working days", "tasks": "Tasks"}


def to_qdate(d):
    from PySide6.QtCore import QDate
    return QDate(d.year, d.month, d.day)


def from_qdate(q) -> date:
    return date(q.year(), q.month(), q.day())


def nice_top(v: float) -> float:
    """Round an axis maximum up to 4 ticks of 1, 2, 2.5 or 5 x 10^k."""
    import math
    raw = v / 4
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= raw - 1e-9:
            return 4 * m * mag
    return v


class BurndownChart(QWidget):
    """Remaining work per day (blue) against the ideal straight line (grey)."""

    def __init__(self):
        super().__init__()
        self.points = []            # [(day, remaining or None, ideal)] at the end of each day
        self.total = 0.0            # all the sprint's work, at its start
        self.unit = "working days"
        self.setMinimumHeight(220)

    def set_points(self, points, unit, total=0.0):
        self.points, self.unit, self.total = points, unit, total
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(46, 16, self.width() - 62, self.height() - 46)
        p.setFont(px_font(9))
        fm = QFontMetricsF(px_font(9))
        p.setPen(QColor("#374151"))
        p.drawText(QRectF(0, 0, self.width(), 14), Qt.AlignHCenter, f"Burndown ({self.unit} left)")
        if not self.points:
            p.setPen(GREY)
            p.drawText(r, Qt.AlignCenter, "Select a sprint")
            return
        top = nice_top(max([self.total] + [pt[1] or 0 for pt in self.points] + [1]))
        n = len(self.points)
        # x: 0 is the start of the first day, k+1 the end of day k
        x = lambda k: r.left() + r.width() * (k + 1) / n
        y = lambda v: r.bottom() - r.height() * v / top
        # axes and grid
        p.setPen(QPen(QColor("#E5E7EB"), 1))
        for k in range(5):
            v = top * k / 4
            p.drawLine(QPointF(r.left(), y(v)), QPointF(r.right(), y(v)))
            p.setPen(QColor("#6B7280"))
            p.drawText(QRectF(0, y(v) - 8, r.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                       f"{v:g}" if v == int(v) else f"{v:.1f}")
            p.setPen(QPen(QColor("#E5E7EB"), 1))
        today = date.today()
        step = max(1, n // 8)
        day_w = r.width() / n
        for k, (d, _, _) in enumerate(self.points):
            if d.weekday() >= 5:
                p.fillRect(QRectF(x(k) - day_w, r.top(), day_w, r.height()), QColor(0, 0, 0, 10))
            if k % step == 0 or k == n - 1:
                p.setPen(QColor("#6B7280"))
                label = f"{d:%d %b}".lstrip("0")
                p.drawText(QRectF(x(k) - day_w / 2 - 30, r.bottom() + 4, 60, 16), Qt.AlignHCenter, label)
            if d == today:
                p.setPen(QPen(QColor("#DC2626"), 1, Qt.DashLine))
                p.drawLine(QPointF(x(k), r.top()), QPointF(x(k), r.bottom()))
        # ideal line: all the work at the start, none at the end
        p.setPen(QPen(GREY, 1.6, Qt.DashLine))
        ideal = QPainterPath(QPointF(r.left(), y(self.total)))
        for k, (_, _, iv) in enumerate(self.points):
            ideal.lineTo(x(k), y(iv))
        p.drawPath(ideal)
        # actual remaining, up to today
        p.setPen(QPen(BLUE, 2.4))
        actual = QPainterPath(QPointF(r.left(), y(self.total)))
        for k, (_, rem, _) in enumerate(self.points):
            if rem is None:
                break
            actual.lineTo(x(k), y(rem))
        p.drawPath(actual)
        for k, (_, rem, _) in enumerate(self.points):
            if rem is not None:
                p.setBrush(BLUE)
                p.drawEllipse(QPointF(x(k), y(rem)), 2.6, 2.6)
        # key
        p.setPen(QPen(BLUE, 2.4))
        kx = r.right() - 150
        p.drawLine(QPointF(kx, r.top() + 6), QPointF(kx + 18, r.top() + 6))
        p.setPen(QColor("#374151"))
        p.drawText(QPointF(kx + 22, r.top() + 10), "Remaining")
        p.setPen(QPen(GREY, 1.6, Qt.DashLine))
        p.drawLine(QPointF(kx + 88, r.top() + 6), QPointF(kx + 106, r.top() + 6))
        p.setPen(QColor("#374151"))
        p.drawText(QPointF(kx + 110, r.top() + 10), "Ideal")
        p.end()


class VelocityChart(QWidget):
    """Committed vs completed work for each completed sprint."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.unit = "working days"
        self.setMinimumHeight(170)

    def set_rows(self, rows, unit):
        self.rows, self.unit = rows[-8:], unit
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(px_font(9))
        p.setPen(QColor("#374151"))
        p.drawText(QRectF(0, 0, self.width(), 14), Qt.AlignHCenter, f"Velocity ({self.unit} per sprint)")
        r = QRectF(40, 18, self.width() - 52, self.height() - 44)
        if not self.rows:
            p.setPen(GREY)
            p.drawText(r, Qt.AlignCenter, "Complete a sprint to see velocity")
            return
        top = max([c for _, c, _ in self.rows] + [1])
        slot = r.width() / len(self.rows)
        bw = min(26, slot / 3)
        for k, (name, committed, done) in enumerate(self.rows):
            cx = r.left() + slot * (k + 0.5)
            for j, (v, col) in enumerate([(committed, QColor("#CBD5E1")), (done, BLUE)]):
                h = r.height() * v / top
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(cx - bw - 1 + j * (bw + 2), r.bottom() - h, bw, h), 2, 2)
            p.setPen(QColor("#6B7280"))
            p.drawText(QRectF(cx - slot / 2, r.bottom() + 4, slot, 16), Qt.AlignHCenter,
                       QFontMetricsF(px_font(9)).elidedText(name, Qt.ElideRight, slot - 4))
        avg = sum(d for _, _, d in self.rows) / len(self.rows)
        p.setPen(QColor("#374151"))
        p.drawText(QRectF(r.left(), r.top() - 2, r.width(), 14), Qt.AlignRight,
                   f"average completed {avg:.1f}")
        p.end()


class CompleteDialog(QDialog):
    """Where should the unfinished tasks go?"""

    def __init__(self, project: Project, sid: int, parent=None):
        super().__init__(parent)
        sp = project.sprints[sid]
        self.setWindowTitle(f"Complete {sp.name}")
        v = QVBoxLayout(self)
        tasks = project.sprint_tasks(sid)
        left = [i for i in tasks if not project.nodes[i].done]
        v.addWidget(QLabel(f"<b>{len(tasks) - len(left)} of {len(tasks)}</b> tasks are done."))
        self.target = QComboBox()
        later = [s for s in project.ordered_sprints(include_closed=False) if s.id != sid]
        for s in later:
            self.target.addItem(f"{s.name}  ({s.start:%d %b}–{s.end:%d %b})", s.id)
        self.target.addItem("Backlog (no sprint)", None)
        if left:
            v.addWidget(QLabel(f"Move the {len(left)} unfinished task(s) to:"))
            v.addWidget(self.target)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Complete sprint")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def move_to(self):
        return self.target.currentData()


class SprintsView(QWidget):
    show_sprint_tasks = Signal(int)

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self._loading = False
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self._load())
        lv.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = QPushButton("+ Sprint")
        self.b_add.clicked.connect(self._add)
        self.b_start = QPushButton("Start")
        self.b_start.clicked.connect(lambda: self.current() and project.start_sprint(self.current()))
        self.b_done = QPushButton("Complete…")
        self.b_done.clicked.connect(self.complete)
        self.b_del = QPushButton("Delete")
        self.b_del.clicked.connect(self._delete)
        for b in (self.b_add, self.b_start, self.b_done, self.b_del):
            row.addWidget(b)
        lv.addLayout(row)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.textEdited.connect(lambda t: self._set(name=t))
        form.addRow("Name", self.name)
        dates = QHBoxLayout()
        self.start = QDateEdit()
        self.end = QDateEdit()
        for ed in (self.start, self.end):
            ed.setCalendarPopup(True)
            ed.setDisplayFormat("ddd d MMM yyyy")
        self.start.dateChanged.connect(lambda q: self._set(start=from_qdate(q)))
        self.end.dateChanged.connect(lambda q: self._set(end=from_qdate(q)))
        dates.addWidget(self.start)
        dates.addWidget(QLabel("to"))
        dates.addWidget(self.end)
        form.addRow("Dates", dates)
        self.goal = QPlainTextEdit()
        self.goal.setFixedHeight(54)
        self.goal.setPlaceholderText("Sprint goal, e.g. 'Prototype mount ready for test fit'")
        self.goal.textChanged.connect(lambda: self._set(goal=self.goal.toPlainText()))
        form.addRow("Goal", self.goal)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow("", self.summary)
        rv.addLayout(form)
        mr = QHBoxLayout()
        mr.addWidget(QLabel("Count work in"))
        self.measure = QComboBox()
        for k, name in MEASURES.items():
            self.measure.addItem(name, k)
        self.measure.activated.connect(lambda _: self.refresh())
        mr.addWidget(self.measure)
        mr.addStretch()
        self.b_show = QPushButton("Show its tasks")
        self.b_show.setToolTip("Filter every page to this sprint's tasks")
        self.b_show.clicked.connect(lambda: self.current() and self.show_sprint_tasks.emit(self.current()))
        mr.addWidget(self.b_show)
        rv.addLayout(mr)
        self.burndown = BurndownChart()
        rv.addWidget(self.burndown, 2)
        self.velocity = VelocityChart()
        rv.addWidget(self.velocity, 1)
        split.addWidget(right)
        split.setSizes([300, 700])
        h.addWidget(split)
        self.refresh()

    # ------------------------------------------------------------------
    def current(self) -> int | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def select(self, sid):
        for r in range(self.list.count()):
            if self.list.item(r).data(Qt.UserRole) == sid:
                self.list.setCurrentRow(r)

    def refresh(self):
        p = self.project
        keep = self.current()
        self.list.blockSignals(True)
        self.list.clear()
        for sp in p.ordered_sprints():
            tasks = p.sprint_tasks(sp.id)
            done = len(p.sprint_done(sp.id))
            it = QListWidgetItem(dot_icon(STATE_COLORS[sp.state]),
                                 f"{sp.name}  ·  {sp.start:%d %b}–{sp.end:%d %b}\n"
                                 f"{SPRINT_STATES[sp.state]}  ·  {done}/{len(tasks)} done")
            it.setData(Qt.UserRole, sp.id)
            self.list.addItem(it)
        self.list.blockSignals(False)
        if keep in p.sprints:
            self.select(keep)
        elif self.list.count():
            act = p.active_sprint()
            self.select(act.id if act else self.list.item(self.list.count() - 1).data(Qt.UserRole))
        self._load()

    def _load(self):
        p, sid = self.project, self.current()
        has = sid in p.sprints
        for w in (self.name, self.start, self.end, self.goal, self.b_start, self.b_done,
                  self.b_del, self.b_show):
            w.setEnabled(has)
        measure = self.measure.currentData()
        unit = "tasks" if measure == "tasks" else "working days"
        self.velocity.set_rows(p.velocity(measure), unit)
        if not has:
            self.summary.setText("No sprints yet. <b>+ Sprint</b> adds one, then drag tasks into "
                                 "it on the Board (Group by: Sprint).")
            self.burndown.set_points([], unit)
            return
        sp = p.sprints[sid]
        self._loading = True
        try:
            if not self.name.hasFocus():
                self.name.setText(sp.name)
            self.start.setDate(to_qdate(sp.start))
            self.end.setDate(to_qdate(sp.end))
            if self.goal.toPlainText() != sp.goal:
                self.goal.setPlainText(sp.goal)
        finally:
            self._loading = False
        closed = sp.state == "closed"
        for w in (self.name, self.start, self.end, self.goal):
            w.setEnabled(not closed)
        self.b_start.setEnabled(sp.state == "planned")
        self.b_done.setEnabled(not closed)
        tasks = p.sprint_tasks(sid)
        done = p.sprint_done(sid)
        effort = sum(p.task_effort(i, measure) for i in tasks)
        effort_done = sum(p.task_effort(i, measure) for i in done)
        work_days = sum(1 for k in range((sp.end - sp.start).days + 1)
                        if p.calendar().is_workday(date.fromordinal(sp.start.toordinal() + k)))
        state = {"planned": "Planned", "active": "<b style='color:#2563EB'>Active</b>",
                 "closed": f"<b style='color:#16A34A'>Completed</b> "
                           f"{sp.closed_on:%d %b %Y}" if sp.closed_on else "Completed"}[sp.state]
        self.summary.setText(f"{state} · {work_days} working days · {len(done)} of {len(tasks)} "
                             f"tasks done · {effort_done:g} of {effort:g} {unit}")
        self.burndown.set_points(p.burndown(sid, measure), unit, effort)

    def _set(self, **ch):
        if self._loading or self.current() not in self.project.sprints:
            return
        self.project.update_sprint(self.current(), **ch)

    def _add(self):
        sp = self.project.add_sprint()
        self.refresh()
        self.select(sp.id)
        self.name.setFocus()
        self.name.selectAll()

    def _delete(self):
        sid = self.current()
        if sid is None:
            return
        n = len(self.project.sprint_tasks(sid))
        if n and QMessageBox.question(self, "Delete sprint",
                                      f"Delete {self.project.sprints[sid].name}? Its {n} task(s) "
                                      "go back to the backlog.") != QMessageBox.Yes:
            return
        self.project.delete_sprint(sid)

    def complete(self, move_to="ask"):
        sid = self.current()
        if sid is None:
            return
        if move_to == "ask":
            dlg = CompleteDialog(self.project, sid, self)
            if not dlg.exec():
                return
            move_to = dlg.move_to()
        moved = self.project.complete_sprint(sid, move_to)
        return moved
