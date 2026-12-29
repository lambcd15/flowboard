"""Planner-style task tracking controls, shared by the side panel and the
Tasks page: progress (status), priority, labels, checklist and notes.

TrackingBox edits whichever tasks it is pointed at (set_tasks) straight
through the Project, so every change is undoable and both views redraw.
LabelsDialog edits the board's label list (names and colours).
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from .model import LABEL_COLORS, PRIORITIES, PRIORITY_COLORS, STATUSES, Project


def dot_icon(color: str, size: int = 12, ring: bool = False) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor(color).darker(130) if ring else Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


def status_icon(status: str, size: int = 16) -> QIcon:
    from .canvas import draw_status          # lazy: canvas imports a lot
    from PySide6.QtCore import QPointF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_status(p, QPointF(size / 2, size / 2), status, size / 2 - 1.5)
    p.end()
    return QIcon(pm)


class FlowLayout(QLayout):
    """Lays widgets out left to right, wrapping onto new lines (for label chips)."""

    def __init__(self, parent=None, spacing=4):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do_layout(self, rect, test):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            w = it.sizeHint()
            if x + w.width() > rect.right() and line_h > 0:
                x, y = rect.x(), y + line_h + self.spacing()
                line_h = 0
            if not test:
                it.setGeometry(QRect(x, y, w.width(), w.height()))
            x += w.width() + self.spacing()
            line_h = max(line_h, w.height())
        return y + line_h - rect.y()


def chip_style(color: str, on: bool) -> str:
    c = QColor(color)
    if on:
        return (f"QToolButton {{ background: {c.name()}; color: white; border: 1px solid "
                f"{c.darker(130).name()}; border-radius: 9px; padding: 1px 8px; }}")
    return (f"QToolButton {{ background: white; color: {c.darker(120).name()}; border: 1px dashed "
            f"{c.name()}; border-radius: 9px; padding: 1px 8px; }}")


class TrackingBox(QGroupBox):
    """Progress, priority, labels, checklist and notes for the given tasks."""

    edit_labels = Signal()

    def __init__(self, project: Project, title="Progress and details", parent=None):
        super().__init__(title, parent)
        self.project = project
        self.ids: list[int] = []
        self._loading = False
        g = QFormLayout(self)

        self.status = QComboBox()
        for key, name in STATUSES.items():
            self.status.addItem(status_icon(key), name, key)
        self.status.activated.connect(lambda _: self._set(status=self.status.currentData()))
        g.addRow("Progress", self.status)

        self.priority = QComboBox()
        for key, name in PRIORITIES.items():
            self.priority.addItem(dot_icon(PRIORITY_COLORS[key]), name, key)
        self.priority.activated.connect(lambda _: self._set(priority=self.priority.currentData()))
        g.addRow("Priority", self.priority)

        # labels: one chip per board label, click to put on / take off
        lab = QWidget()
        lv = QVBoxLayout(lab)
        lv.setContentsMargins(0, 0, 0, 0)
        self.chips_host = QWidget()
        self.chips = FlowLayout(self.chips_host)
        lv.addWidget(self.chips_host)
        lr = QHBoxLayout()
        self.new_label = QLineEdit()
        self.new_label.setPlaceholderText("New label…")
        self.new_label.returnPressed.connect(self._add_label)
        lr.addWidget(self.new_label, 1)
        el = QPushButton("Edit…")
        el.setToolTip("Rename, recolour or delete the board's labels")
        el.clicked.connect(self._edit_labels)
        lr.addWidget(el)
        lv.addLayout(lr)
        g.addRow("Labels", lab)

        # checklist
        self.checklist = QListWidget()
        self.checklist.setFixedHeight(96)
        self.checklist.itemChanged.connect(self._checklist_changed)
        self.checklist.setToolTip("Tick items off · double-click to edit · Delete to remove")
        self.checklist.keyPressEvent = self._checklist_key
        g.addRow("Checklist", self.checklist)
        self.check_add = QLineEdit()
        self.check_add.setPlaceholderText("Add an item and press Enter")
        self.check_add.returnPressed.connect(self._add_check)
        g.addRow("", self.check_add)
        self.check_count = QLabel()
        self.check_count.setStyleSheet("color: #6B7280;")
        g.addRow("", self.check_count)

        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes: details, links, part numbers…")
        self.notes.setFixedHeight(70)
        self.notes.textChanged.connect(self._notes_changed)
        g.addRow("Notes", self.notes)

        project.settings_changed.connect(self.refresh)

    # ------------------------------------------------------------ loading
    def set_tasks(self, ids):
        self.ids = [i for i in ids if i in self.project.nodes and self.project.nodes[i].kind == "box"]
        self.refresh()

    def refresh(self):
        if not self.ids or self.ids[0] not in self.project.nodes:
            return
        n = self.project.nodes[self.ids[0]]
        self._loading = True
        try:
            self.status.setCurrentIndex(max(0, self.status.findData(n.status)))
            self.priority.setCurrentIndex(max(0, self.priority.findData(n.priority)))
            while self.chips.count():
                w = self.chips.takeAt(0).widget()
                if w:
                    w.setParent(None)        # gone at once, not just later
                    w.deleteLater()
            for name, color in self.project.settings.labels:
                b = QToolButton()
                b.setText(name)
                b.setCheckable(True)
                on = all(name in self.project.nodes[i].labels for i in self.ids)
                b.setChecked(on)
                b.setStyleSheet(chip_style(color, on))
                b.toggled.connect(lambda on, nm=name, btn=b, c=color: self._toggle_label(nm, on, btn, c))
                self.chips.addWidget(b)
                b.show()                 # widgets added to a shown parent start hidden
            if not self.project.settings.labels:
                hint = QLabel("No labels yet: type one below")
                hint.setStyleSheet("color: #6B7280;")
                self.chips.addWidget(hint)
                hint.show()
            self.chips_host.updateGeometry()
            single = len(self.ids) == 1
            for w in (self.checklist, self.check_add, self.notes):
                w.setEnabled(single)
            self.checklist.clear()
            for text, done in (n.checklist if single else []):
                it = QListWidgetItem(text)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
                it.setCheckState(Qt.Checked if done else Qt.Unchecked)
                self.checklist.addItem(it)
            done = sum(1 for _, c in n.checklist if c)
            self.check_count.setText(f"{done} of {len(n.checklist)} done" if single and n.checklist
                                     else "" if single else "(select one task to edit its checklist)")
            if self.notes.toPlainText() != (n.notes if single else ""):
                self.notes.setPlainText(n.notes if single else "")
        finally:
            self._loading = False

    # -------------------------------------------------------------- edits
    def _set(self, coalesce=None, **ch):
        if self._loading or not self.ids:
            return
        self.project.update_many({i: dict(ch) for i in self.ids}, coalesce)

    def _toggle_label(self, name, on, btn, color):
        btn.setStyleSheet(chip_style(color, on))
        if self._loading:
            return
        ch = {}
        for i in self.ids:
            cur = list(self.project.nodes[i].labels)
            if on and name not in cur:
                ch[i] = {"labels": cur + [name]}
            elif not on and name in cur:
                ch[i] = {"labels": [x for x in cur if x != name]}
        self.project.update_many(ch)

    def _add_label(self):
        name = self.new_label.text().strip()
        if not name:
            return
        self.new_label.clear()
        with self.project.batch():
            self.project.add_label(name)
            self.project.update_many({i: {"labels": self.project.nodes[i].labels + [name]}
                                      for i in self.ids if name not in self.project.nodes[i].labels})
        self.refresh()

    def _edit_labels(self):
        LabelsDialog(self.project, self).exec()
        self.refresh()

    def _checklist_items(self):
        return [[self.checklist.item(r).text(), self.checklist.item(r).checkState() == Qt.Checked]
                for r in range(self.checklist.count())]

    def _checklist_changed(self, _item):
        if self._loading or len(self.ids) != 1:
            return
        self.project.update_node(self.ids[0], checklist=self._checklist_items())

    def _add_check(self):
        text = self.check_add.text().strip()
        if not text or len(self.ids) != 1:
            return
        self.check_add.clear()
        n = self.project.nodes[self.ids[0]]
        self.project.update_node(n.id, checklist=n.checklist + [[text, False]])

    def _checklist_key(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.checklist.currentRow() >= 0 \
                and len(self.ids) == 1:
            items = self._checklist_items()
            del items[self.checklist.currentRow()]
            self.project.update_node(self.ids[0], checklist=items)
            return
        QListWidget.keyPressEvent(self.checklist, e)

    def _notes_changed(self):
        if self._loading or len(self.ids) != 1:
            return
        self.project.update_node(self.ids[0], coalesce=("notes", self.ids[0]),
                                 notes=self.notes.toPlainText())


class LabelsDialog(QDialog):
    """Add, rename, recolour and delete the board's labels."""

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Labels")
        self.project = project
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Labels can go on any task. Double-click to rename."))
        self.list = QListWidget()
        self.list.itemChanged.connect(self._renamed)
        v.addWidget(self.list)
        row = QHBoxLayout()
        for text, slot in [("Add…", self._add), ("Colour…", self._recolour), ("Delete", self._delete)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        v.addWidget(bb)
        self._fill()

    def _fill(self):
        self.list.blockSignals(True)
        self.list.clear()
        for name, color in self.project.settings.labels:
            it = QListWidgetItem(dot_icon(color, 14), name)
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            used = sum(1 for n in self.project.nodes.values() if name in n.labels)
            it.setToolTip(f"On {used} task(s)")
            self.list.addItem(it)
        self.list.blockSignals(False)

    def _renamed(self, it):
        old, new = it.data(Qt.UserRole), it.text().strip()
        if new and new != old:
            if new in {n for n, _ in self.project.settings.labels}:
                QMessageBox.information(self, "Labels", f"There is already a label called “{new}”.")
            else:
                self.project.rename_label(old, new)
        self._fill()

    def _add(self):
        name, ok = QInputDialog.getText(self, "New label", "Label name:")
        if ok and name.strip():
            self.project.add_label(name)
            self._fill()

    def _current(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _recolour(self):
        name = self._current()
        if not name:
            return
        c = QColorDialog.getColor(QColor(self.project.label_color(name)), self, f"Colour for {name}")
        if c.isValid():
            self.project.set_labels([[n, c.name() if n == name else col]
                                     for n, col in self.project.settings.labels])
            self._fill()

    def _delete(self):
        name = self._current()
        if not name:
            return
        used = sum(1 for n in self.project.nodes.values() if name in n.labels)
        if used and QMessageBox.question(
                self, "Delete label", f"Delete “{name}”? It comes off {used} task(s).") != QMessageBox.Yes:
            return
        self.project.set_labels([x for x in self.project.settings.labels if x[0] != name])
        self._fill()


__all__ = ["TrackingBox", "LabelsDialog", "FlowLayout", "status_icon", "dot_icon", "LABEL_COLORS"]
