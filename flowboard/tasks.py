"""The Tasks page: Planner-style list and board views, with search and filters.

    FilterBar   search box + Filter menu, shared by every page (MainWindow
                puts it above the tabs and applies it to all three views)
    TasksPage   List view (sortable table) or Board view (columns you drag
                cards between), and a details pane for the selected task

Everything edits the Project, so changes show on the flowchart and the Gantt
straight away and can be undone.
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QPointF, QRectF, QSize,
                            QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtGui import QAction, QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit,
                               QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea,
                               QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTableView,
                               QToolButton, QVBoxLayout, QWidget)

from .canvas import DONE_C, draw_priority, draw_status, px_font
from .filters import (BACKLOG, CURRENT_SPRINT, DUE_BUCKETS, DUE_WINDOWS, NO_SECTION, UNASSIGNED,
                      TaskFilter, bucket_date, due_bucket)
from .model import PRIORITIES, PRIORITY_COLORS, STATUSES, Project
from .tracking import TrackingBox, dot_icon, status_icon

MUTED = QColor("#6B7280")
LATE = QColor("#DC2626")
GROUPS = {"section": "Section", "status": "Progress", "priority": "Priority",
          "person": "Assigned to", "label": "Label", "due": "Due", "sprint": "Sprint"}


def initials_of(name: str) -> str:
    """'Sam (engineering)' -> 'S', 'Jo Smith' -> 'JS' (bracketed words are skipped)."""
    words = [w for w in name.split() if not w.startswith("(")] or name.split()
    letters = [next((ch for ch in w if ch.isalnum()), "") for w in words]
    return "".join(letters[:2]).upper() or "?"


def one_line(text: str) -> str:
    return " ".join((text or "").split()) or "(untitled)"


def fmt(d: date | None) -> str:
    return f"{d:%a %d %b}" if d else ""


def to_qdate(d):
    from PySide6.QtCore import QDate
    return QDate(d.year, d.month, d.day)


def from_qdate(q) -> date:
    return date(q.year(), q.month(), q.day())


# ============================================================================
class StickyMenu(QMenu):
    """A menu that stays open while you tick several options."""

    def mouseReleaseEvent(self, e):
        a = self.activeAction()
        if a is not None and a.isCheckable() and a.isEnabled():
            a.trigger()
            return
        super().mouseReleaseEvent(e)


class FilterBar(QWidget):
    """Search box, Filter menu and a match count.  Emits changed(TaskFilter)."""

    changed = Signal(object)

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.filter = TaskFilter()
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 3, 6, 3)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search tasks  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(240)
        self.search.setMaximumWidth(340)
        self.search.textChanged.connect(self._text)
        h.addWidget(self.search)
        self.button = QToolButton()
        self.button.setText("Filter")
        self.button.setPopupMode(QToolButton.InstantPopup)
        self.menu = StickyMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.button.setMenu(self.menu)
        h.addWidget(self.button)
        self.me: int | None = None                 # which person I am (on a shared board)
        self.mine = QPushButton("My tasks")
        self.mine.setCheckable(True)
        self.mine.setToolTip("Only the tasks assigned to you")
        self.mine.toggled.connect(self._mine_toggled)
        self.mine.hide()
        h.addWidget(self.mine)
        self.summary = QLabel()
        self.summary.setStyleSheet("color: #2563EB;")
        h.addWidget(self.summary, 1)
        self.clear_btn = QPushButton("Clear filters")
        self.clear_btn.clicked.connect(self.clear)
        h.addWidget(self.clear_btn)
        self.count = QLabel()
        self.count.setStyleSheet("color: #6B7280;")
        h.addWidget(self.count)
        self._update_labels()

    def set_filter(self, f: TaskFilter):
        self.filter = f
        if self.search.text() != f.text:
            self.search.blockSignals(True)
            self.search.setText(f.text)
            self.search.blockSignals(False)
        self._update_labels()
        self.changed.emit(f)

    def clear(self):
        self.set_filter(TaskFilter())

    def set_me(self, pid):
        """Show the My tasks button (pid = my person id), or hide it (None)."""
        self.me = pid
        self.mine.setVisible(pid is not None)
        if pid is None and self.mine.isChecked():
            self.mine.setChecked(False)

    def _mine_toggled(self, on):
        if self.me is None:
            return
        people = set(self.filter.people)
        people = (people | {self.me}) if on else (people - {self.me})
        self.set_filter(self.filter.copy(people=people))

    def _text(self, t):
        self.set_filter(self.filter.copy(text=t))

    def set_count(self, shown: int, total: int):
        self.count.setText(f"{shown} of {total} tasks" if self.filter.active() else f"{total} tasks")

    def _update_labels(self):
        f = self.filter
        desc = f.describe(self.project)
        n = sum(bool(x) for x in (f.statuses, f.priorities, f.people, f.labels, f.sections,
                                  f.sprints, f.due != "any", f.hide_done))
        self.button.setText(f"Filter ({n})" if n else "Filter")
        if hasattr(self, "mine"):
            self.mine.blockSignals(True)
            self.mine.setChecked(self.me is not None and self.filter.people == {self.me})
            self.mine.blockSignals(False)
        self.summary.setText(desc)
        self.clear_btn.setVisible(f.active())

    def _toggle(self, attr, value):
        s = set(getattr(self.filter, attr))
        s ^= {value}
        self.set_filter(self.filter.copy(**{attr: s}))

    def _build_menu(self):
        m, f, p = self.menu, self.filter, self.project
        m.clear()

        def section(title):
            m.addSection(title)

        def check(text, on, slot, icon=None):
            a = QAction(text, m)
            if icon is not None:
                a.setIcon(icon)
            a.setCheckable(True)
            a.setChecked(on)
            a.triggered.connect(slot)
            m.addAction(a)

        section("Progress")
        for k, name in STATUSES.items():
            check(name, k in f.statuses, lambda _=0, k=k: self._toggle("statuses", k), status_icon(k))
        check("Hide completed tasks", f.hide_done,
              lambda on: self.set_filter(self.filter.copy(hide_done=on)))
        section("Due")
        for k, name in DUE_WINDOWS.items():
            check(name, f.due == k, lambda _=0, k=k: self.set_filter(self.filter.copy(due=k)))
        section("Priority")
        for k, name in PRIORITIES.items():
            check(name, k in f.priorities, lambda _=0, k=k: self._toggle("priorities", k),
                  dot_icon(PRIORITY_COLORS[k]))
        section("Assigned to")
        for pid, person in p.people.items():
            check(person.name, pid in f.people, lambda _=0, k=pid: self._toggle("people", k),
                  dot_icon(person.color))
        check("Unassigned", UNASSIGNED in f.people, lambda _=0: self._toggle("people", UNASSIGNED))
        if p.settings.labels:
            section("Labels")
            for name, color in p.settings.labels:
                check(name, name in f.labels, lambda _=0, k=name: self._toggle("labels", k),
                      dot_icon(color))
        section("Section")
        for sec in p.ordered_sections():
            check(sec.name, sec.id in f.sections, lambda _=0, k=sec.id: self._toggle("sections", k),
                  dot_icon(sec.color))
        check("No section", NO_SECTION in f.sections, lambda _=0: self._toggle("sections", NO_SECTION))
        section("Sprint")
        check("Current sprint", CURRENT_SPRINT in f.sprints,
              lambda _=0: self._toggle("sprints", CURRENT_SPRINT))
        for sp in p.ordered_sprints(include_closed=False):
            check(sp.name, sp.id in f.sprints, lambda _=0, k=sp.id: self._toggle("sprints", k))
        check("Backlog (no sprint)", BACKLOG in f.sprints, lambda _=0: self._toggle("sprints", BACKLOG))
        m.addSeparator()
        clear = m.addAction("Clear all filters")
        clear.triggered.connect(self.clear)


# ============================================================================
(L_DONE, L_TASK, L_STATUS, L_PRIORITY, L_LABELS, L_PEOPLE, L_SECTION, L_SPRINT, L_START, L_DUE,
 L_CHECK, L_ID) = range(12)
LIST_COLS = ["", "Task", "Progress", "Priority", "Labels", "Assigned to", "Section", "Sprint",
             "Start", "Due", "Checklist", "#"]
PRIORITY_RANK = {"urgent": 0, "important": 1, "medium": 2, "low": 3}
STATUS_RANK = {"todo": 0, "doing": 1, "done": 2}


class TasksModel(QAbstractTableModel):
    """One row per task that the filter lets through."""

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.ids: list[int] = []

    def set_ids(self, ids):
        if ids != self.ids:
            self.beginResetModel()
            self.ids = list(ids)
            self.endResetModel()
        elif self.ids:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.ids) - 1, len(LIST_COLS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(LIST_COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return LIST_COLS[section]
        if orientation == Qt.Horizontal and role == Qt.ToolTipRole and section == L_DONE:
            return "Tick to mark complete"
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == L_DONE:
            f |= Qt.ItemIsUserCheckable
        if index.column() == L_TASK:
            f |= Qt.ItemIsEditable
        return f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.ids):
            return None
        p = self.project
        n = p.nodes.get(self.ids[index.row()])
        if n is None:
            return None
        c = index.column()
        if role == Qt.CheckStateRole and c == L_DONE:
            return Qt.Checked if n.done else Qt.Unchecked
        if role == Qt.DisplayRole:
            return {L_TASK: one_line(n.text), L_STATUS: STATUSES[n.status],
                    L_PRIORITY: PRIORITIES[n.priority], L_LABELS: ", ".join(n.labels),
                    L_PEOPLE: ", ".join(p.person_names(n.people)),
                    L_SECTION: p.sections[n.section].name if n.section in p.sections else "",
                    L_SPRINT: p.sprints[n.sprint].name if n.sprint in p.sprints else "",
                    L_START: fmt(n.start),
                    L_DUE: (("⚠ " if self._late(n) else "") + fmt(n.deadline)) if n.deadline else "",
                    L_CHECK: (f"{sum(1 for _, d in n.checklist if d)}/{len(n.checklist)}"
                              if n.checklist else ""),
                    L_ID: n.id}.get(c)
        if role == Qt.EditRole and c == L_TASK:
            return n.text
        if role == Qt.UserRole:                        # sort keys
            return {L_DONE: int(n.done), L_TASK: one_line(n.text).lower(),
                    L_STATUS: STATUS_RANK[n.status], L_PRIORITY: PRIORITY_RANK[n.priority],
                    L_LABELS: ", ".join(n.labels).lower(),
                    L_PEOPLE: ", ".join(p.person_names(n.people)).lower(),
                    L_SECTION: p.sections[n.section].name.lower() if n.section in p.sections else "~",
                    L_SPRINT: p.sprints[n.sprint].start.toordinal() if n.sprint in p.sprints else 10 ** 7,
                    L_START: n.start.toordinal() if n.start else 10 ** 7,
                    L_DUE: n.deadline.toordinal() if n.deadline else 10 ** 7,
                    L_CHECK: len(n.checklist), L_ID: n.id}.get(c)
        if role == Qt.DecorationRole:
            if c == L_STATUS:
                return status_icon(n.status)
            if c == L_PRIORITY:
                return dot_icon(PRIORITY_COLORS[n.priority])
            if c == L_LABELS and n.labels:
                return dot_icon(p.label_color(n.labels[0]))
            if c == L_SECTION and n.section in p.sections:
                return dot_icon(p.sections[n.section].color)
        if role == Qt.FontRole and c == L_TASK and n.done:
            f = QFont()
            f.setStrikeOut(True)
            return f
        if role == Qt.ForegroundRole:
            if n.done and c == L_TASK:
                return MUTED
            if c == L_DUE and self._late(n):
                return LATE
            if c == L_ID:
                return MUTED
        if role == Qt.ToolTipRole and c == L_TASK and n.notes:
            return n.notes
        return None

    def _late(self, n) -> bool:
        return bool(n.deadline and not n.done and n.deadline < date.today())

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid():
            return False
        nid = self.ids[index.row()]
        if role == Qt.CheckStateRole and index.column() == L_DONE:
            self.project.set_done([nid], value in (Qt.Checked, Qt.Checked.value, 2))
            return True
        if role == Qt.EditRole and index.column() == L_TASK:
            self.project.update_node(nid, text=str(value))
            return True
        return False


# ============================================================================
CARD_W = 248


class CardDelegate(QStyledItemDelegate):
    """Draws a task as a Planner card: labels, title, then due date,
    checklist and people along the bottom."""

    def __init__(self, page: "TasksPage"):
        super().__init__(page)
        self.page = page

    def _node(self, index):
        return self.page.project.nodes.get(index.data(Qt.UserRole))

    def sizeHint(self, option, index):
        n = self._node(index)
        if n is None:
            return QSize(CARD_W, 40)
        fm = QFontMetricsF(px_font(11))
        text_h = fm.boundingRect(QRectF(0, 0, CARD_W - 52, 400), int(Qt.TextWordWrap),
                                 one_line(n.text)).height()
        h = 12 + (10 if n.labels else 0) + min(text_h, fm.height() * 3) + 8 + 18 + 8
        return QSize(CARD_W, int(h))

    def paint(self, p: QPainter, option, index):
        n = self._node(index)
        if n is None:
            return
        proj = self.page.project
        r = QRectF(option.rect).adjusted(4, 3, -4, -3)
        selected = bool(option.state & QStyle.State_Selected)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#2563EB") if selected else QColor("#D1D5DB"), 2 if selected else 1))
        p.setBrush(QColor("#F9FAFB") if n.done else QColor("white"))
        p.drawRoundedRect(r, 6, 6)
        if n.color.upper() not in ("#FFFFFF", "#FFF"):     # box colour as a left stripe
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(n.color).darker(110))
            p.drawRoundedRect(QRectF(r.left(), r.top(), 5, r.height()), 2, 2)
        y = r.top() + 8
        x = r.left() + 12
        if n.labels:
            lx = x
            for name in n.labels:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(proj.label_color(name)))
                p.drawRoundedRect(QRectF(lx, y, 28, 6), 3, 3)
                lx += 32
                if lx > r.right() - 30:
                    break
            y += 10
        draw_status(p, QPointF(x + 7, y + 8), n.status)
        draw_priority(p, QRectF(r.right() - 26, y + 2, 18, 12), n.priority)
        f = px_font(11)
        f.setStrikeOut(n.done)
        p.setFont(f)
        p.setPen(MUTED if n.done else QColor("#111827"))
        fm = QFontMetricsF(f)
        tr = QRectF(x + 22, y, r.width() - 60, fm.height() * 3)
        p.drawText(tr, int(Qt.TextWordWrap | Qt.AlignTop | Qt.AlignLeft), one_line(n.text))
        used = fm.boundingRect(tr, int(Qt.TextWordWrap), one_line(n.text)).height()
        y += min(used, fm.height() * 3) + 8
        # bottom line: due · checklist · people
        small = px_font(9)
        p.setFont(small)
        sfm = QFontMetricsF(small)
        bx = x
        if n.deadline:
            late = not n.done and n.deadline < date.today()
            text = ("⚠ " if late else "") + f"{n.deadline:%d %b}"
            w = sfm.horizontalAdvance(text) + 10
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FEE2E2") if late else QColor("#F3F4F6"))
            p.drawRoundedRect(QRectF(bx, y, w, 16), 3, 3)
            p.setPen(LATE if late else MUTED)
            p.drawText(QRectF(bx, y, w, 16), Qt.AlignCenter, text)
            bx += w + 6
        if n.checklist:
            done = sum(1 for _, c in n.checklist if c)
            text = f"☑ {done}/{len(n.checklist)}"
            p.setPen(DONE_C if done == len(n.checklist) else MUTED)
            w = sfm.horizontalAdvance(text) + 4
            p.drawText(QRectF(bx, y, w, 16), Qt.AlignVCenter | Qt.AlignLeft, text)
            bx += w + 6
        if n.notes:
            p.setPen(MUTED)
            p.drawText(QRectF(bx, y, 16, 16), Qt.AlignCenter, "≡")
            bx += 18
        px = r.right() - 8
        for pid in reversed(n.people):                # initials in coloured circles
            person = proj.people.get(pid)
            if person is None:
                continue
            px -= 18
            if px < bx:
                break
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(person.color))
            p.drawEllipse(QRectF(px, y, 16, 16))
            p.setPen(QColor("white"))
            initials = initials_of(person.name)
            p.drawText(QRectF(px, y, 16, 16), Qt.AlignCenter, initials[:2])
        p.restore()

    @staticmethod
    def tick_rect(option_rect, n) -> QRectF:
        r = QRectF(option_rect).adjusted(4, 3, -4, -3)
        y = r.top() + 8 + (10 if n.labels else 0)
        return QRectF(r.left() + 12, y, 16, 16)


class BoardList(QListWidget):
    """One board column; cards can be dragged to other columns."""

    dropped = Signal(list, object, object)          # ids, from key, to key

    def __init__(self, page: "TasksPage", key):
        super().__init__()
        self.page, self.key = page, key
        self.setItemDelegate(page.card_delegate)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setFixedWidth(CARD_W + 20)
        self.setSpacing(1)
        self.setStyleSheet("QListWidget { background: #F3F4F6; border: none; }"
                           "QListWidget::item:selected { background: transparent; }")

    def dropEvent(self, e):
        src = e.source()
        if isinstance(src, BoardList):
            ids = [it.data(Qt.UserRole) for it in src.selectedItems()]
            if ids and src.key != self.key:
                e.setDropAction(Qt.IgnoreAction)   # the page rebuilds the columns itself
                e.accept()
                key_from = src.key
                QTimer.singleShot(0, lambda: self.dropped.emit(ids, key_from, self.key))
                return
        e.ignore()

    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if it is not None and e.button() == Qt.LeftButton:
            n = self.page.project.nodes.get(it.data(Qt.UserRole))
            if n is not None and CardDelegate.tick_rect(self.visualItemRect(it), n).adjusted(
                    -3, -3, 3, 3).contains(QPointF(e.position())):
                self.page.project.set_done([n.id], not n.done)     # tick the card off
                e.accept()
                return
        super().mousePressEvent(e)


# ============================================================================
class TasksPage(QWidget):
    show_on_flowchart = Signal(int)
    message = Signal(str)

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.visible_ids: list[int] | None = None      # from the filter (None = all)
        self.group = "section"
        self.selected: list[int] = []                  # task ids shown in the details pane
        self.card_delegate = CardDelegate(self)
        self._loading = False

        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 4)
        top = QHBoxLayout()
        self.view_buttons = QButtonGroup(self)
        for k, (text, tip) in enumerate([("List", "A sortable list of every task"),
                                         ("Board", "Cards in columns: drag them between columns"),
                                         ("Calendar", "A month at a time: drag tasks to new days"),
                                         ("Sprints", "Plan, start and complete sprints; burndown "
                                                     "and velocity")]):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setToolTip(tip)
            self.view_buttons.addButton(b, k)
            top.addWidget(b)
        self.view_buttons.button(1).setChecked(True)
        self.view_buttons.idClicked.connect(self._view_changed)
        top.addSpacing(12)
        top.addWidget(QLabel("Group by"))
        self.group_by = QComboBox()
        for k, name in GROUPS.items():
            self.group_by.addItem(name, k)
        self.group_by.activated.connect(lambda _: self._set_group(self.group_by.currentData()))
        top.addWidget(self.group_by)
        self.add_btn = QPushButton("+ Task")
        self.add_btn.setToolTip("Add a task (it lives in the Gantt; put it on the flowchart later)")
        self.add_btn.clicked.connect(lambda: self.add_task(None))
        top.addWidget(self.add_btn)
        top.addStretch()
        v.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        self.stack = QStackedWidget()
        # list view
        self.model = TasksModel(project)
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.UserRole)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(L_ID, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        for c, w in {L_DONE: 28, L_TASK: 260, L_STATUS: 110, L_PRIORITY: 96, L_LABELS: 140,
                     L_PEOPLE: 140, L_SECTION: 120, L_SPRINT: 100, L_START: 90, L_DUE: 96,
                     L_CHECK: 70,
                     L_ID: 40}.items():
            self.table.setColumnWidth(c, w)
        self.table.selectionModel().selectionChanged.connect(self._list_selection)
        self.table.doubleClicked.connect(self._list_double_click)
        self.stack.addWidget(self.table)
        # board view
        self.board_area = QScrollArea()
        self.board_area.setWidgetResizable(True)
        self.board_host = QWidget()
        self.board_row = QHBoxLayout(self.board_host)
        self.board_row.setAlignment(Qt.AlignLeft)
        self.board_area.setWidget(self.board_host)
        self.columns: list[BoardList] = []
        self.stack.addWidget(self.board_area)
        # calendar (month) view
        from .calendar_view import CalendarView
        self.calendar = CalendarView(self)
        self.calendar.grid.task_clicked.connect(self._calendar_click)
        self.calendar.grid.add_task_on.connect(self._calendar_add)
        self.calendar.grid.message.connect(self.message.emit)
        self.stack.addWidget(self.calendar)
        # sprints
        from .sprints_view import SprintsView
        self.sprints = SprintsView(project)
        self.stack.addWidget(self.sprints)
        self.stack.setCurrentIndex(1)
        split.addWidget(self.stack)
        self.details = self._build_details()
        split.addWidget(self.details)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 320])
        v.addWidget(split, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self.refresh)
        project.changed.connect(self._timer.start)
        project.settings_changed.connect(self._timer.start)
        self.refresh()

    # ------------------------------------------------------------ details
    def _build_details(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(300)
        w = QWidget()
        v = QVBoxLayout(w)
        self.d_empty = QLabel("Select a task to see its details.\n\nTick the circle on a card to "
                              "mark it complete, or drag cards between columns.")
        self.d_empty.setWordWrap(True)
        self.d_empty.setStyleSheet("color: #6B7280;")
        v.addWidget(self.d_empty)
        self.d_box = QWidget()
        dv = QVBoxLayout(self.d_box)
        dv.setContentsMargins(0, 0, 0, 0)
        self.d_title = QLineEdit()
        self.d_title.setStyleSheet("font-size: 14px; font-weight: bold;")
        self.d_title.textEdited.connect(lambda t: self._set(("text", self._one()), text=t))
        dv.addWidget(self.d_title)
        form = QFormLayout()
        self.d_section = QComboBox()
        self.d_section.activated.connect(lambda _: self._set(section=self.d_section.currentData()))
        form.addRow("Section", self.d_section)
        self.d_sprint = QComboBox()
        self.d_sprint.activated.connect(lambda _: self._set(sprint=self.d_sprint.currentData()))
        form.addRow("Sprint", self.d_sprint)
        self.d_people = QListWidget()
        self.d_people.setFixedHeight(80)
        self.d_people.itemChanged.connect(self._people_changed)
        form.addRow("Assigned to", self.d_people)
        self.d_has_start = QCheckBox()
        self.d_start = QDateEdit()
        self.d_start.setCalendarPopup(True)
        self.d_start.setDisplayFormat("ddd d MMM yyyy")
        sr = QHBoxLayout()
        sr.addWidget(self.d_has_start)
        sr.addWidget(self.d_start, 1)
        self.d_has_start.toggled.connect(self._start_toggled)
        self.d_start.dateChanged.connect(lambda q: self._loading or not self.d_has_start.isChecked()
                                         or self._set(start=from_qdate(q)))
        form.addRow("Start", sr)
        self.d_has_due = QCheckBox()
        self.d_due = QDateEdit()
        self.d_due.setCalendarPopup(True)
        self.d_due.setDisplayFormat("ddd d MMM yyyy")
        dr = QHBoxLayout()
        dr.addWidget(self.d_has_due)
        dr.addWidget(self.d_due, 1)
        self.d_has_due.toggled.connect(self._due_toggled)
        self.d_due.dateChanged.connect(lambda q: self._loading or not self.d_has_due.isChecked()
                                       or self._set(deadline=from_qdate(q)))
        form.addRow("Due", dr)
        dv.addLayout(form)
        self.d_tracking = TrackingBox(self.project)
        dv.addWidget(self.d_tracking)
        row = QHBoxLayout()
        self.d_show = QPushButton("Show on flowchart")
        self.d_show.clicked.connect(lambda: self._one() and self.show_on_flowchart.emit(self._one()))
        row.addWidget(self.d_show)
        dele = QPushButton("Delete task")
        dele.clicked.connect(lambda: self.selected and self.project.delete(node_ids=self.selected))
        row.addWidget(dele)
        dv.addLayout(row)
        v.addWidget(self.d_box)
        v.addStretch()
        scroll.setWidget(w)
        return scroll

    def _one(self):
        return self.selected[0] if len(self.selected) >= 1 else None

    def _set(self, coalesce=None, **ch):
        if self._loading or not self.selected:
            return
        self.project.update_many({i: dict(ch) for i in self.selected}, coalesce)

    def _start_toggled(self, on):
        if self._loading:
            return
        self.d_start.setEnabled(on)
        self._set(start=from_qdate(self.d_start.date()) if on else None)

    def _due_toggled(self, on):
        if self._loading:
            return
        self.d_due.setEnabled(on)
        self._set(deadline=from_qdate(self.d_due.date()) if on else None)

    def _people_changed(self, _it):
        if self._loading or not self.selected:
            return
        chosen = [self.d_people.item(r).data(Qt.UserRole) for r in range(self.d_people.count())
                  if self.d_people.item(r).checkState() == Qt.Checked]
        self._set(people=chosen)

    def _load_details(self):
        ids = [i for i in self.selected if i in self.project.nodes]
        self.selected = ids
        self.d_empty.setVisible(not ids)
        self.d_box.setVisible(bool(ids))
        if not ids:
            return
        p = self.project
        n = p.nodes[ids[0]]
        self._loading = True
        try:
            if not self.d_title.hasFocus():
                self.d_title.setText(n.text if len(ids) == 1 else f"{len(ids)} tasks selected")
            self.d_title.setEnabled(len(ids) == 1)
            self.d_section.clear()
            self.d_section.addItem("(no section)", None)
            for sec in p.ordered_sections():
                self.d_section.addItem(dot_icon(sec.color), sec.name, sec.id)
            self.d_section.setCurrentIndex(max(0, self.d_section.findData(n.section)))
            self.d_sprint.clear()
            self.d_sprint.addItem("Backlog (no sprint)", None)
            for sp in p.ordered_sprints():
                if sp.state != "closed" or sp.id == n.sprint:
                    self.d_sprint.addItem(sp.name + (" (active)" if sp.state == "active" else ""), sp.id)
            self.d_sprint.setCurrentIndex(max(0, self.d_sprint.findData(n.sprint)))
            self.d_people.clear()
            for person in p.people.values():
                it = QListWidgetItem(dot_icon(person.color), person.name)
                it.setData(Qt.UserRole, person.id)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if person.id in n.people else Qt.Unchecked)
                self.d_people.addItem(it)
            self.d_has_start.setChecked(n.start is not None)
            self.d_start.setEnabled(n.start is not None)
            self.d_start.setDate(to_qdate(n.start or date.today()))
            self.d_has_due.setChecked(n.deadline is not None)
            self.d_due.setEnabled(n.deadline is not None)
            self.d_due.setDate(to_qdate(n.deadline or date.today()))
            self.d_show.setEnabled(len(ids) == 1 and n.on_flow)
        finally:
            self._loading = False
        self.d_tracking.set_tasks(ids)

    # ------------------------------------------------------------- views
    def _view_changed(self, k):
        self.stack.setCurrentIndex(k)
        self.group_by.setEnabled(k == 1)
        self.add_btn.setEnabled(k != 3)
        self.details.setVisible(k != 3)          # the sprints view has its own editor
        self.refresh()

    def _set_group(self, key):
        self.group = key
        self.group_by.setCurrentIndex(self.group_by.findData(key))
        self.refresh()

    def set_visible(self, ids):
        self.visible_ids = None if ids is None else list(ids)
        self.refresh()

    def task_ids(self) -> list[int]:
        """Tasks to show, in Gantt order."""
        if self.visible_ids is not None:
            return [i for i in self.visible_ids if i in self.project.nodes
                    and self.project.nodes[i].is_task]
        return TaskFilter().apply(self.project)

    def refresh(self):
        ids = self.task_ids()
        self.model.set_ids(ids)
        if self.stack.currentIndex() == 1:
            self._build_board(ids)
        elif self.stack.currentIndex() == 2:
            self.calendar.refresh()
        elif self.stack.currentIndex() == 3:
            self.sprints.refresh()
        self._load_details()

    # ---------------------------------------------------------- calendar
    def show_calendar(self, month: date | None = None):
        self.view_buttons.button(2).setChecked(True)
        self._view_changed(2)
        if month:
            self.calendar.show_month(month)

    def _calendar_click(self, nid, add):
        if nid < 0:
            self.selected = []
        elif add:
            self.selected = [i for i in self.selected if i != nid] + \
                ([] if nid in self.selected else [nid])
        else:
            self.selected = [nid]
        self.calendar.refresh()
        self._load_details()

    def _calendar_add(self, day):
        n = self.project.add_task("New task", start=day)
        self.selected = [n.id]
        self.refresh()
        self.d_title.setFocus()
        self.d_title.selectAll()

    # ------------------------------------------------------------- board
    def columns_for(self, ids) -> list[tuple[object, str, QColor | None, list[int]]]:
        """[(key, title, colour, task ids)] for the current grouping."""
        p, g, today = self.project, self.group, date.today()
        cols: list = []
        if g == "section":
            cols.append((None, "No section", None))
            cols += [(s.id, s.name, QColor(s.color)) for s in p.ordered_sections()]
            key = lambda n: n.section if n.section in p.sections else None
        elif g == "status":
            cols = [(k, name, None) for k, name in STATUSES.items()]
            key = lambda n: n.status
        elif g == "priority":
            cols = [(k, name, QColor(PRIORITY_COLORS[k])) for k, name in PRIORITIES.items()]
            key = lambda n: n.priority
        elif g == "person":
            cols = [(UNASSIGNED, "Unassigned", None)]
            cols += [(pid, person.name, QColor(person.color)) for pid, person in p.people.items()]
            key = None
        elif g == "label":
            cols = [(None, "No label", None)]
            cols += [(name, name, QColor(c)) for name, c in p.settings.labels]
            key = None
        elif g == "sprint":
            cols = [(None, "Backlog", None)]
            for sp in p.ordered_sprints(include_closed=False):
                title = sp.name + (" (active)" if sp.state == "active" else "") + \
                    f"  {sp.start:%d %b}–{sp.end:%d %b}"
                cols.append((sp.id, title, QColor("#2563EB") if sp.state == "active" else None))
            # tasks of completed sprints are history: not in any column
            key = lambda n: (None if n.sprint not in p.sprints else
                             "closed" if p.sprints[n.sprint].state == "closed" else n.sprint)
        else:  # due
            cols = [(k, name, LATE if k == "late" else None) for k, name in DUE_BUCKETS.items()]
            key = lambda n: due_bucket(n.deadline, n.done, today)
        out = []
        for k, title, color in cols:
            members = []
            for i in ids:
                n = p.nodes[i]
                if g == "person":
                    hit = (k in n.people) or (k == UNASSIGNED and not n.people)
                elif g == "label":
                    hit = (k in n.labels) or (k is None and not n.labels)
                else:
                    hit = key(n) == k
                if hit:
                    members.append(i)
            # finished cards sink to the bottom of each column, as in Planner
            members.sort(key=lambda i: p.nodes[i].done)
            out.append((k, title, color, members))
        return out

    def _build_board(self, ids):
        cols = self.columns_for(ids)
        shape = (self.group, [(k, t, c.name() if c else None, m) for k, t, c, m in cols])
        if shape == getattr(self, "_board_shape", None):
            for lst in self.columns:             # same cards in the same places: just repaint
                lst.viewport().update()
            return
        self._board_shape = shape
        sel = set(self.selected)
        while self.board_row.count():
            it = self.board_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.columns = []
        for key, title, color, members in cols:
            col = QFrame()
            col.setFixedWidth(CARD_W + 34)
            col.setStyleSheet("QFrame { background: #F3F4F6; border-radius: 6px; }")
            cv = QVBoxLayout(col)
            cv.setContentsMargins(6, 6, 6, 6)
            head = QLabel(f"<b>{title}</b>  <span style='color:#6B7280'>{len(members)}</span>")
            if color is not None:
                head.setStyleSheet(f"border-left: 4px solid {color.name()}; padding-left: 6px;")
            cv.addWidget(head)
            lst = BoardList(self, key)
            for i in members:
                it = QListWidgetItem()
                it.setData(Qt.UserRole, i)
                lst.addItem(it)
                if i in sel:
                    it.setSelected(True)
            lst.itemSelectionChanged.connect(lambda l=lst: self._board_selection(l))
            lst.dropped.connect(self.move_cards)
            cv.addWidget(lst, 1)
            add = QPushButton("+ Add task")
            add.setFlat(True)
            add.clicked.connect(lambda _=False, k=key: self.add_task(k))
            cv.addWidget(add)
            self.board_row.addWidget(col)
            self.columns.append(lst)
        if self.group == "section":
            b = QPushButton("+ Section")
            b.setFixedWidth(110)
            b.clicked.connect(self._add_section)
            self.board_row.addWidget(b, 0, Qt.AlignTop)
        elif self.group == "sprint":
            b = QPushButton("+ Sprint")
            b.setFixedWidth(110)
            b.clicked.connect(lambda: self.project.add_sprint())
            self.board_row.addWidget(b, 0, Qt.AlignTop)

    def _board_selection(self, lst):
        if self._loading:
            return
        ids = [it.data(Qt.UserRole) for it in lst.selectedItems()]
        if ids:
            self._loading = True
            try:
                for other in self.columns:       # one column's selection at a time
                    if other is not lst:
                        other.clearSelection()
            finally:
                self._loading = False
        self.selected = ids
        self._load_details()

    def grouping_change(self, n, key_from, key_to) -> dict:
        """What changes when a card moves from one column to another."""
        g = self.group
        if g == "section":
            return {"section": key_to}
        if g == "status":
            return {"status": key_to}
        if g == "priority":
            return {"priority": key_to}
        if g == "person":
            people = [x for x in n.people if x != key_from]
            if key_to != UNASSIGNED and key_to not in people:
                people.append(key_to)
            return {"people": people if key_to != UNASSIGNED else []}
        if g == "label":
            labels = [x for x in n.labels if x != key_from]
            if key_to is not None and key_to not in labels:
                labels.append(key_to)
            return {"labels": labels if key_to is not None else []}
        if g == "due":
            if key_to == "late":
                return {}
            return {"deadline": bucket_date(key_to, date.today())}
        if g == "sprint":
            return {"sprint": key_to}
        return {}

    def move_cards(self, ids, key_from, key_to):
        p = self.project
        ch = {i: self.grouping_change(p.nodes[i], key_from, key_to) for i in ids if i in p.nodes}
        ch = {i: c for i, c in ch.items() if c}
        if not ch:
            if self.group == "due" and key_to == "late":
                self.message.emit("Cards can't be made late on purpose: pick a date instead.")
            return
        self.selected = list(ch)
        p.update_many(ch)

    def add_task(self, key):
        p = self.project
        with p.batch():
            n = p.add_task("New task", section=key if self.group == "section" else None)
            if self.group != "section" and key is not None and self.stack.currentIndex() == 1:
                ch = self.grouping_change(n, None, key)
                if ch:
                    p.update_node(n.id, **ch)
        self.selected = [n.id]
        self.refresh()
        self.d_title.setFocus()
        self.d_title.selectAll()

    def _add_section(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "New section", "Section name:")
        if ok and name.strip():
            self.project.add_section(name.strip())

    # -------------------------------------------------------------- list
    def _list_selection(self, *_):
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        self.selected = [self.model.ids[r] for r in sorted(rows) if r < len(self.model.ids)]
        self._load_details()

    def _list_double_click(self, idx):
        if idx.column() != L_TASK:
            self.d_title.setFocus()


__all__ = ["FilterBar", "TasksPage", "TasksModel", "GROUPS"]
