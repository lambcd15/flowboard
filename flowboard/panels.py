"""Side panel and dialogs: properties of the selection, people, settings,
and the keyboard shortcut list."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
                               QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from .model import BOX_SIZES, EDGE_STYLES, LINE_STYLES, PALETTE, PEOPLE_COLORS, TITLE_ALIGN, Project
from .tracking import TrackingBox


def swatch_icon(color: str, size=14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(QColor(color))
    return QIcon(pm)


def to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def from_qdate(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


class ColorRow(QWidget):
    """A row of colour swatches plus a 'more colours' button."""
    picked = Signal(str)

    def __init__(self, palette=PALETTE):
        super().__init__()
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        for i, (name, col) in enumerate(palette):
            b = QToolButton()
            b.setFixedSize(22, 22)
            b.setToolTip(f"{name}  ({i + 1})")
            b.setStyleSheet(f"QToolButton {{ background: {col}; border: 1px solid #9CA3AF;"
                            f" border-radius: 3px; }} QToolButton:hover {{ border: 2px solid #2563EB; }}")
            b.clicked.connect(lambda _=False, c=col: self.picked.emit(c))
            lay.addWidget(b, 0, i)
        more = QToolButton()
        more.setText("…")
        more.setFixedSize(22, 22)
        more.setToolTip("More colours")
        more.clicked.connect(self._custom)
        lay.addWidget(more, 0, len(palette))
        lay.setColumnStretch(len(palette) + 1, 1)

    def _custom(self):
        c = QColorDialog.getColor(QColor("#DBEAFE"), self, "Choose colour")
        if c.isValid():
            self.picked.emit(c.name().upper())


class PropertiesPanel(QWidget):
    """Edits whatever is selected on the flowchart."""
    manage_people = Signal()

    def __init__(self, project: Project, scene):
        super().__init__()
        self.project, self.scene = project, scene
        self._loading = False
        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.stack)

        self.stack.addWidget(self._build_empty())    # 0
        self.stack.addWidget(self._build_node())     # 1
        self.stack.addWidget(self._build_edge())     # 2
        self.stack.addWidget(self._build_multi())    # 3
        # long choices (e.g. "Manual (dragged by hand)") mustn't force the panel wider
        for combo in self.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)

        scene.selectionChanged.connect(self.refresh)
        project.node_changed.connect(self._maybe_refresh)
        project.edge_changed.connect(self._maybe_refresh)
        project.people_changed.connect(self.refresh)
        project.sections_changed.connect(self.refresh)
        project.settings_changed.connect(self.refresh)
        project.reset.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------- pages
    def _build_empty(self):
        """Quick-reference card shown when nothing is selected.
        Keep it in step with SHORTCUTS_HTML (F1) whenever a command is added."""
        w = QLabel(EMPTY_PANEL_HTML)
        w.setAlignment(Qt.AlignTop)
        w.setWordWrap(True)
        w.setTextFormat(Qt.RichText)
        w.setStyleSheet("color: #4B5563;")
        # Scrolls rather than stretching the window when the panel is short.
        sa = QScrollArea()
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QScrollArea.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return sa

    def _build_node(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        self.node_title = QLabel()
        self.node_title.setStyleSheet("font-weight: bold;")
        v.addWidget(self.node_title)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("Text (or double-click the box)")
        self.text_edit.setFixedHeight(80)
        self.text_edit.textChanged.connect(self._text_changed)
        v.addWidget(self.text_edit)

        form = QFormLayout()
        self.node_colors = ColorRow()
        self.node_colors.picked.connect(self.scene.set_color)
        form.addRow("Colour", self.node_colors)

        size_row = QHBoxLayout()
        self.size_buttons = []
        for key, label in [("S", "Small"), ("M", "Medium"), ("L", "Large"), ("W", "Wide")]:
            b = QPushButton(key)
            b.setToolTip(f"{label} {BOX_SIZES[key][0]}×{BOX_SIZES[key][1]}")
            b.setFixedWidth(34)
            b.clicked.connect(lambda _=False, k=key: self.scene.set_size(k))
            size_row.addWidget(b)
            self.size_buttons.append(b)
        size_row.addStretch()
        self.size_row_widget = QWidget()
        self.size_row_widget.setLayout(size_row)
        size_row.setContentsMargins(0, 0, 0, 0)
        form.addRow("Size", self.size_row_widget)

        # boundary-only controls
        self.frame_row = QWidget()
        fr = QVBoxLayout(self.frame_row)
        fr.setContentsMargins(0, 0, 0, 0)
        frl = QHBoxLayout()
        frl.addWidget(QLabel("Border"))
        self.frame_line = QComboBox()
        for key, name in LINE_STYLES.items():
            self.frame_line.addItem(name, key)
        self.frame_line.activated.connect(lambda _: self._set_nodes(line=self.frame_line.currentData()))
        frl.addWidget(self.frame_line, 1)
        fr.addLayout(frl)
        fra = QHBoxLayout()
        fra.addWidget(QLabel("Title"))
        self.frame_align = QComboBox()
        for key, name in TITLE_ALIGN.items():
            self.frame_align.addItem(name, key)
        self.frame_align.activated.connect(
            lambda _: self._set_nodes(align=self.frame_align.currentData()))
        fra.addWidget(self.frame_align, 1)
        fr.addLayout(fra)
        to_sec = QPushButton("Make a Gantt section from this boundary")
        to_sec.setToolTip("Every task inside the boundary goes into a new Gantt section\n"
                          "named after it.")
        to_sec.clicked.connect(lambda: [self.scene.section_from_frame(i)
                                        for i in self.scene.selected_node_ids()
                                        if self.project.nodes[i].kind == "frame"])
        fr.addWidget(to_sec)
        reset = QPushButton("Reset outline to a rectangle")
        reset.setToolTip("Undo any custom shape: back to a plain rectangle around it.")
        reset.clicked.connect(lambda: [self.scene.reset_frame_outline(i)
                                       for i in self.scene.selected_node_ids()
                                       if self.project.nodes[i].kind == "frame"])
        fr.addWidget(reset)
        hint = QLabel("Drag the <b>title strip</b> to move the boundary and everything inside it.<br>"
                      "Shape it like an arrow: drag an <b>edge</b> to slide it, drag a "
                      "<b>corner</b> to move it, drag an edge's <b>middle dot</b> (or "
                      "double-click the edge) to split it, double-click a corner to remove it.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #4B5563;")
        fr.addWidget(hint)
        v.addWidget(self.frame_row)

        self.font_spin = QSpinBox()
        self.font_spin.setRange(6, 48)
        self.font_spin.setSuffix(" pt")
        self.font_spin.valueChanged.connect(
            lambda v: self._set_nodes(coalesce="font", font_size=v))
        form.addRow("Text size", self.font_spin)
        v.addLayout(form)

        # schedule (Gantt) section ------------------------------------------
        self.sched_box = QGroupBox("Gantt timeline")
        g = QFormLayout(self.sched_box)
        self.in_gantt = QCheckBox("Show in Gantt chart")
        self.in_gantt.toggled.connect(lambda on: self._set_nodes(in_gantt=on))
        g.addRow(self.in_gantt)

        self.section = QComboBox()
        self.section.activated.connect(self._section_chosen)
        g.addRow("Section", self.section)

        self.has_start = QCheckBox()
        self.has_start.setToolTip("Untick to leave the task unscheduled")
        self.start_edit = QDateEdit()
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setDisplayFormat("ddd d MMM yyyy")
        start_row = QHBoxLayout()
        start_row.addWidget(self.has_start)
        start_row.addWidget(self.start_edit, 1)
        self.has_start.toggled.connect(self._start_toggled)
        self.start_edit.dateChanged.connect(self._start_changed)
        g.addRow("Start", start_row)

        self.duration = QSpinBox()
        self.duration.setRange(1, 9999)
        self.duration.setSuffix(" working days")
        self.duration.valueChanged.connect(
            lambda v: self._set_nodes(coalesce="duration", duration=v))
        g.addRow("Duration", self.duration)
        self.end_label = QLabel("–")
        g.addRow("Finishes", self.end_label)

        # due date: a target finish to work towards
        self.has_due = QCheckBox()
        self.has_due.setToolTip("Tick to set a date this item must be finished by")
        self.due_edit = QDateEdit()
        self.due_edit.setCalendarPopup(True)
        self.due_edit.setDisplayFormat("ddd d MMM yyyy")
        due_row = QHBoxLayout()
        due_row.addWidget(self.has_due)
        due_row.addWidget(self.due_edit, 1)
        self.has_due.toggled.connect(self._due_toggled)
        self.due_edit.dateChanged.connect(self._due_changed)
        g.addRow("Due by", due_row)
        self.due_status = QLabel()
        self.due_status.setWordWrap(True)
        g.addRow("", self.due_status)
        self.fit_due = QPushButton("Schedule to finish on the due date")
        self.fit_due.setToolTip("Works back from the due date: sets the start so the task\n"
                                "ends exactly on it (or the last working day before).")
        self.fit_due.clicked.connect(lambda: self.project.schedule_to_due(self.scene.selected_node_ids()))
        g.addRow(self.fit_due)

        self.box_dates = QComboBox()
        for label, key in [("Board setting", "default"), ("Show", "show"), ("Hide", "hide")]:
            self.box_dates.addItem(label, key)
        self.box_dates.setToolTip("Show or hide the dates under this box's text.\n"
                                  "'Board setting' follows View → Show dates on boxes (T).")
        self.box_dates.activated.connect(lambda _: self._set_nodes(show_dates=self.box_dates.currentData()))
        g.addRow("Dates on box", self.box_dates)

        self.progress = QSpinBox()
        self.progress.setRange(0, 100)
        self.progress.setSuffix(" %")
        self.progress.setSingleStep(10)
        self.progress.valueChanged.connect(
            lambda v: self._set_nodes(coalesce="progress", progress=v))
        g.addRow("Done", self.progress)

        self.people_list = QListWidget()
        self.people_list.setFixedHeight(96)
        self.people_list.itemChanged.connect(self._people_changed)
        g.addRow("People", self.people_list)
        mp = QPushButton("Manage people…")
        mp.clicked.connect(self.manage_people.emit)
        g.addRow(mp)
        off = QPushButton("Take off flowchart (keep as Gantt task)")
        off.setToolTip("The box disappears from the board but stays in the Gantt chart.\n"
                       "Put it back from the Gantt page (right-click → Put on flowchart).")
        off.clicked.connect(lambda: self._set_nodes(on_flow=False, in_gantt=True))
        g.addRow(off)
        v.addWidget(self.sched_box)
        # progress, priority, labels, checklist, notes (Planner-style)
        self.tracking = TrackingBox(self.project)
        v.addWidget(self.tracking)
        v.addStretch()
        return page

    def _build_edge(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        t = QLabel("Arrow")
        t.setStyleSheet("font-weight: bold;")
        v.addWidget(t)
        self.edge_desc = QLabel()
        self.edge_desc.setWordWrap(True)
        self.edge_desc.setStyleSheet("color: #4B5563;")
        v.addWidget(self.edge_desc)
        form = QFormLayout()
        self.edge_label = QLineEdit()
        self.edge_label.setPlaceholderText("Optional label, e.g. 'Yes'")
        self.edge_label.textEdited.connect(
            lambda s: self._set_edges(coalesce="label", label=s))
        form.addRow("Label", self.edge_label)
        self.edge_style = QComboBox()
        for k, name in EDGE_STYLES.items():
            self.edge_style.addItem(name, k)
        self.edge_style.currentIndexChanged.connect(
            lambda _: self._set_edges(style=self.edge_style.currentData()))
        form.addRow("Route", self.edge_style)
        self.edge_line = QComboBox()
        self.edge_line.addItem("Automatic (dashed if drawing only)", "auto")
        for key, name in LINE_STYLES.items():
            self.edge_line.addItem(name, key)
        self.edge_line.activated.connect(lambda _: self._set_edges(line=self.edge_line.currentData()))
        form.addRow("Line", self.edge_line)
        edge_palette = [("Slate", "#78889A"), ("Black", "#1F2937"), ("Blue", "#2563EB"),
                        ("Green", "#16A34A"), ("Orange", "#EA580C"), ("Red", "#DC2626"),
                        ("Purple", "#7C3AED")]
        self.edge_colors = ColorRow(edge_palette)
        self.edge_colors.picked.connect(lambda c: self._set_edges(color=c))
        form.addRow("Colour", self.edge_colors)
        self.edge_link = QComboBox()
        self.edge_link.addItem("Sequential – target starts after source", "seq")
        self.edge_link.addItem("Parallel – can run at the same time (∥)", "par")
        self.edge_link.addItem("Drawing only – not in the Gantt (dashed)", "none")
        self.edge_link.setToolTip(
            "Sequential: the Gantt keeps the target after the source. If you drag it to\n"
            "overlap anyway, the overlap is kept and flagged with a purple hatch.\n"
            "Parallel: the arrow still shows the flow, but the tasks may run side by side\n"
            "with no flag.  Drawing only: for notes, feedback loops and the like.")
        self.edge_link.activated.connect(self._link_chosen)
        form.addRow("Gantt link", self.edge_link)
        self.edge_overlap = QSpinBox()
        self.edge_overlap.setRange(0, 999)
        self.edge_overlap.setSuffix(" working days")
        self.edge_overlap.setToolTip("How much the target may overlap the source (0 = none).\n"
                                     "Set automatically when you drag a task to overlap.")
        self.edge_overlap.valueChanged.connect(
            lambda v: self._set_edges(coalesce="lag", lag=-v))
        form.addRow("Overlap allowed", self.edge_overlap)
        v.addLayout(form)
        hint = QLabel("Drag a straight run of the arrow to slide it, drag a bend (●) to move it. "
                      "Double-click the arrow to add a bend, double-click a bend to remove it.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #4B5563;")
        v.addWidget(hint)
        reset = QPushButton("Reset to automatic route")
        reset.clicked.connect(lambda: [self.project.update_edge(i, style="auto", points=[])
                                       for i in self.scene.selected_edge_ids()])
        v.addWidget(reset)
        rev = QPushButton("Reverse direction")
        rev.clicked.connect(lambda: [self.project.reverse_edge(i)
                                     for i in self.scene.selected_edge_ids()])
        v.addWidget(rev)
        v.addStretch()
        return page

    def _build_multi(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        self.multi_label = QLabel()
        self.multi_label.setStyleSheet("font-weight: bold;")
        v.addWidget(self.multi_label)
        v.addWidget(QLabel("Colour for all selected:"))
        c = ColorRow()
        c.picked.connect(self.scene.set_color)
        v.addWidget(c)
        v.addWidget(QLabel("Size for all selected boxes:"))
        row = QHBoxLayout()
        for key in BOX_SIZES:
            b = QPushButton(key)
            b.setFixedWidth(34)
            b.clicked.connect(lambda _=False, k=key: self.scene.set_size(k))
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        hint = QLabel("<b>L</b> links the selected boxes in the order you selected them.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #4B5563;")
        v.addWidget(hint)
        v.addStretch()
        return page

    # ----------------------------------------------------------- refresh
    def _maybe_refresh(self, _id):
        if not self._loading:
            self.refresh()

    def refresh(self):
        try:
            self._refresh()
        except RuntimeError:     # widgets already deleted while the app closes
            pass

    def _refresh(self):
        nodes = self.scene.selected_node_ids()
        edges = self.scene.selected_edge_ids()
        self._loading = True
        try:
            if len(nodes) == 1 and not edges:
                self._load_node(self.project.nodes[nodes[0]])
                self.stack.setCurrentIndex(1)
            elif len(edges) == 1 and not nodes:
                self._load_edge(self.project.edges[edges[0]])
                self.stack.setCurrentIndex(2)
            elif nodes or edges:
                self.multi_label.setText(f"{len(nodes)} box(es)/note(s), {len(edges)} arrow(s)")
                self.stack.setCurrentIndex(3)
            else:
                self.stack.setCurrentIndex(0)
        finally:
            self._loading = False

    def _load_node(self, n):
        is_box = n.kind == "box"
        is_frame = n.kind == "frame"
        self.node_title.setText("Box" if is_box else "Boundary" if is_frame else "Note")
        self.frame_row.setVisible(is_frame)
        if is_frame:
            self.frame_line.setCurrentIndex(max(0, self.frame_line.findData(n.line)))
            self.frame_align.setCurrentIndex(max(0, self.frame_align.findData(n.align)))
        if self.text_edit.toPlainText() != n.text:
            self.text_edit.setPlainText(n.text)
        self.font_spin.setValue(n.font_size)
        self.size_row_widget.setEnabled(is_box)
        self.size_row_widget.setVisible(not is_frame)
        self.sched_box.setVisible(is_box)
        self.tracking.setVisible(is_box)
        if not is_box:
            return
        self.tracking.set_tasks([i for i in self.scene.selected_node_ids()
                                 if self.project.nodes[i].kind == "box"] or [n.id])
        self.in_gantt.setChecked(n.in_gantt)
        for w in (self.has_start, self.start_edit, self.duration, self.progress, self.people_list,
                  self.has_due, self.box_dates):
            w.setEnabled(n.in_gantt)
        self.has_due.setChecked(n.deadline is not None)
        self.due_edit.setEnabled(n.in_gantt and n.deadline is not None)
        self.due_edit.setDate(to_qdate(n.deadline or self.project.end_date(n.id) or date.today()))
        self.fit_due.setEnabled(n.in_gantt and n.deadline is not None)
        self.box_dates.setCurrentIndex(max(0, self.box_dates.findData(n.show_dates)))
        slack = self.project.slack(n.id)
        if n.deadline is None:
            self.due_status.setText("")
        elif slack is None:
            self.due_status.setText("<span style='color:#6B7280'>Not scheduled yet</span>")
        elif slack < 0:
            self.due_status.setText(f"<span style='color:#DC2626'><b>⚠ {-slack} working day(s) late</b></span>")
        elif slack == 0:
            self.due_status.setText("<span style='color:#B45309'>Finishes on the due date</span>")
        else:
            self.due_status.setText(f"<span style='color:#16A34A'>{slack} working day(s) to spare</span>")
        self.section.clear()
        self.section.addItem("(no section)", None)
        for sec in self.project.ordered_sections():
            self.section.addItem(swatch_icon(sec.color), sec.name, sec.id)
        self.section.addItem("New section…", "new")
        self.section.setCurrentIndex(max(0, self.section.findData(n.section)))
        self.section.setEnabled(n.in_gantt)
        self.has_start.setChecked(n.start is not None)
        self.start_edit.setEnabled(n.in_gantt and n.start is not None)
        self.start_edit.setDate(to_qdate(n.start or date.today()))
        self.duration.setValue(n.duration)
        self.progress.setValue(n.progress)
        end = self.project.end_date(n.id)
        self.end_label.setText(end.strftime("%a %d %b %Y") if end else "not scheduled")
        self.people_list.clear()
        for p in self.project.people.values():
            it = QListWidgetItem(swatch_icon(p.color), p.name)
            it.setData(Qt.UserRole, p.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p.id in n.people else Qt.Unchecked)
            self.people_list.addItem(it)
        if not self.project.people:
            it = QListWidgetItem("(no people yet)")
            it.setFlags(Qt.NoItemFlags)
            self.people_list.addItem(it)

    def _load_edge(self, e):
        s, d = self.project.nodes[e.src], self.project.nodes[e.dst]
        name = lambda n: (n.text.splitlines() or ["(untitled)"])[0][:40]
        self.edge_desc.setText(f"{name(s)}  →  {name(d)}")
        if self.edge_label.text() != e.label:
            self.edge_label.setText(e.label)
        self.edge_style.setCurrentIndex(max(0, self.edge_style.findData(e.style)))
        self.edge_line.setCurrentIndex(max(0, self.edge_line.findData(e.line)))
        kind = e.link if e.dependency else "none"
        self.edge_link.setCurrentIndex(max(0, self.edge_link.findData(kind)))
        self.edge_overlap.setValue(max(0, -e.lag))
        self.edge_overlap.setEnabled(e.dependency and e.link == "seq")

    # ----------------------------------------------------------- writing
    def _set_nodes(self, coalesce=None, **changes):
        if self._loading:
            return
        ids = self.scene.selected_node_ids()
        if ids:
            self._loading = True
            try:
                self.project.update_many({i: dict(changes) for i in ids}, coalesce)
            finally:
                self._loading = False
            self.refresh()

    def _set_edges(self, coalesce=None, **changes):
        if self._loading:
            return
        self._loading = True
        try:
            for i in self.scene.selected_edge_ids():
                self.project.update_edge(i, coalesce=coalesce and (coalesce, i), **changes)
        finally:
            self._loading = False

    def _text_changed(self):
        if self._loading:
            return
        ids = self.scene.selected_node_ids()
        if len(ids) == 1:
            self._loading = True
            try:
                self.project.update_node(ids[0], coalesce=("text", ids[0]),
                                         text=self.text_edit.toPlainText())
            finally:
                self._loading = False

    def _section_chosen(self, _i):
        data = self.section.currentData()
        if data == "new":
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, "New section", "Section name:")
            if ok and name.strip():
                self.project.add_section(name, node_ids=self.scene.selected_node_ids())
            else:
                self.refresh()
            return
        self._set_nodes(section=data)

    def _link_chosen(self, _i):
        kind = self.edge_link.currentData()
        if kind == "none":
            self._set_edges(dependency=False)
        else:
            self._set_edges(dependency=True, link=kind, **({"lag": 0} if kind == "par" else {}))
        self.refresh()

    def _due_toggled(self, on):
        self.due_edit.setEnabled(on)
        self._set_nodes(deadline=from_qdate(self.due_edit.date()) if on else None)

    def _due_changed(self, q):
        if self.has_due.isChecked():
            self._set_nodes(coalesce="deadline", deadline=from_qdate(q))

    def _start_toggled(self, on):
        self.start_edit.setEnabled(on)
        self._set_nodes(start=from_qdate(self.start_edit.date()) if on else None)

    def _start_changed(self, q):
        if self.has_start.isChecked():
            self._set_nodes(coalesce="start", start=from_qdate(q))

    def _people_changed(self, _item):
        if self._loading:
            return
        ids = [self.people_list.item(i).data(Qt.UserRole)
               for i in range(self.people_list.count())
               if self.people_list.item(i).checkState() == Qt.Checked]
        self._set_nodes(people=[i for i in ids if i is not None])

    def focus_text(self):
        self.text_edit.setFocus()
        self.text_edit.selectAll()

    def focus_label(self):
        self.edge_label.setFocus()
        self.edge_label.selectAll()


# ============================================================================
class PeopleDialog(QDialog):
    """Add, rename, recolour and remove people."""

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("People")
        self.resize(340, 380)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Double-click a name to rename it."))
        self.list = QListWidget()
        self.list.itemChanged.connect(self._renamed)
        v.addWidget(self.list)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("New person's name")
        self.name.returnPressed.connect(self._add)
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        row.addWidget(self.name, 1)
        row.addWidget(add)
        v.addLayout(row)
        row2 = QHBoxLayout()
        col = QPushButton("Colour…")
        col.clicked.connect(self._colour)
        rem = QPushButton("Remove")
        rem.clicked.connect(self._remove)
        row2.addWidget(col)
        row2.addWidget(rem)
        row2.addStretch()
        v.addLayout(row2)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._fill()

    def _fill(self):
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.project.people.values():
            it = QListWidgetItem(swatch_icon(p.color), p.name)
            it.setData(Qt.UserRole, p.id)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            self.list.addItem(it)
        self.list.blockSignals(False)

    def _current(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _add(self):
        name = self.name.text().strip()
        if name:
            self.project.add_person(name)
            self.name.clear()
            self._fill()

    def _renamed(self, it):
        name = it.text().strip()
        if name:
            self.project.update_person(it.data(Qt.UserRole), name=name)

    def _colour(self):
        pid = self._current()
        if pid is None:
            return
        c = QColorDialog.getColor(QColor(self.project.people[pid].color), self)
        if c.isValid():
            self.project.update_person(pid, color=c.name().upper())
            self._fill()

    def _remove(self):
        pid = self._current()
        if pid is not None:
            self.project.delete_person(pid)
            self._fill()


class PeoplePicker(QDialog):
    """Tick who works on a task (used from the Gantt table)."""

    def __init__(self, project: Project, selected: list[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Assign people")
        self.project = project
        v = QVBoxLayout(self)
        self.list = QListWidget()
        for p in project.people.values():
            it = QListWidgetItem(swatch_icon(p.color), p.name)
            it.setData(Qt.UserRole, p.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p.id in selected else Qt.Unchecked)
            self.list.addItem(it)
        v.addWidget(self.list)
        manage = QPushButton("Manage people…")
        manage.clicked.connect(self._manage)
        v.addWidget(manage)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _manage(self):
        keep = set(self.selected())
        PeopleDialog(self.project, self).exec()
        self.list.clear()
        for p in self.project.people.values():
            it = QListWidgetItem(swatch_icon(p.color), p.name)
            it.setData(Qt.UserRole, p.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p.id in keep else Qt.Unchecked)
            self.list.addItem(it)

    def selected(self) -> list[int]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]


class SettingsDialog(QDialog):
    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        s = project.settings
        self.setWindowTitle("Board settings")
        form = QFormLayout(self)
        self.title = QLineEdit(s.title)
        form.addRow("Board title", self.title)
        self.skip = QCheckBox("Skip weekends when counting task days")
        self.skip.setChecked(s.skip_weekends)
        form.addRow(self.skip)
        self.holidays = QPlainTextEdit("\n".join(s.holidays))
        self.holidays.setPlaceholderText("One date per line, e.g.\n2026-12-25\n2026-12-28")
        self.holidays.setFixedHeight(110)
        form.addRow("Non-working days", self.holidays)
        self.auto = QCheckBox("Keep dependants after their predecessors (auto-shift)")
        self.auto.setChecked(s.auto_shift)
        form.addRow(self.auto)
        self.target = QCheckBox()
        self.target_edit = QDateEdit()
        self.target_edit.setCalendarPopup(True)
        self.target_edit.setDisplayFormat("ddd d MMM yyyy")
        td = project.target_date()
        self.target.setChecked(td is not None)
        self.target_edit.setDate(to_qdate(td or date.today()))
        self.target_edit.setEnabled(td is not None)
        self.target.toggled.connect(self.target_edit.setEnabled)
        trow = QHBoxLayout()
        trow.addWidget(self.target)
        trow.addWidget(self.target_edit, 1)
        form.addRow("Whole-job target date", trow)
        self.show_sched = QCheckBox("Show dates on flowchart boxes (each box can override)")
        self.show_sched.setChecked(s.show_schedule)
        form.addRow(self.show_sched)
        self.date_style = QComboBox()
        self.date_style.addItem("1 Dec → 7 Dec", "range")
        self.date_style.addItem("Start 1 Dec · End 7 Dec", "labelled")
        self.date_style.setCurrentIndex(max(0, self.date_style.findData(s.box_date_style)))
        form.addRow("Date style on boxes", self.date_style)
        self.show_people = QCheckBox("Show people on flowchart boxes")
        self.show_people.setChecked(s.show_people)
        form.addRow(self.show_people)
        self.flag_ov = QCheckBox("Flag tasks that overlap a task they follow (purple hatch)")
        self.flag_ov.setChecked(s.flag_overlaps)
        form.addRow(self.flag_ov)
        self.snap = QCheckBox("Snap boxes to grid")
        self.snap.setChecked(s.snap)
        form.addRow(self.snap)
        self.error = QLabel()
        self.error.setStyleSheet("color: #DC2626;")
        form.addRow(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _ok(self):
        days = []
        for line in self.holidays.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                days.append(date.fromisoformat(line).isoformat())
            except ValueError:
                self.error.setText(f"'{line}' isn't a date. Use YYYY-MM-DD.")
                return
        self.project.set_settings(title=self.title.text().strip() or "Untitled board",
                                  skip_weekends=self.skip.isChecked(),
                                  holidays=sorted(set(days)),
                                  auto_shift=self.auto.isChecked(),
                                  show_schedule=self.show_sched.isChecked(),
                                  show_people=self.show_people.isChecked(),
                                  box_date_style=self.date_style.currentData(),
                                  target_date=(from_qdate(self.target_edit.date()).isoformat()
                                               if self.target.isChecked() else None),
                                  snap=self.snap.isChecked(),
                                  flag_overlaps=self.flag_ov.isChecked())
        self.accept()


EMPTY_PANEL_HTML = """
<b>Nothing selected</b><br><br>
<b>Add</b><br>
<b>B</b> box · <b>1–4</b> box sizes · <b>N</b> note<br>
<b>Ctrl+G</b> boundary (sub-section) around the selection<br>
<b>Shift+B</b> / <b>Shift+R</b> linked box below / right<br>
Hover a box, click a side's <b>+</b> (or <b>Ctrl+arrow</b>) to grow the flow<br>
<b>Double-click</b> the board for a new box<br><br>
<b>Arrows</b><br>
<b>A</b> arrow tool (drag box → box)<br>
<b>L</b> link selected boxes in order<br>
<b>Drag an arrow</b> to hand-route it · <b>double-click</b> it to add a bend<br>
Select an arrow to set it <b>solid, dashed or dotted</b><br><br>
<b>Edit</b><br>
<b>Enter / F2</b> edit text · <b>Esc</b> finish<br>
<b>C</b> colour · <b>Del</b> delete · <b>Ctrl+D</b> duplicate · <b>Ctrl+C / X / V</b> copy / cut / paste<br>
<b>X</b> tick off / un-tick · click a box's <b>circle</b> to tick it<br>
<b>Arrow keys</b> nudge (Shift for fine)<br>
<b>] / [</b> to front / back · <b>Ctrl+] / Ctrl+[</b> one step forward / back (boxes, arrows, boundaries)<br>
<b>Ctrl+Z / Ctrl+Y</b> undo / redo<br><br>
<b>Select</b><br>
<b>Shift+click</b> add/remove · <b>drag</b> the board for a selection box<br>
<b>Alt+click</b> pick from everything under the cursor (overlapping things)<br>
<b>Ctrl+A</b> all · <b>Ctrl+Shift+I</b> invert · <b>Esc</b> deselect<br>
<b>Right-click</b> a box → <i>Highlight connections</i> (Esc clears)<br>
Right-click a boundary → <i>Highlight what's inside</i> or <i>Make a Gantt section</i><br>
Boundary outline: drag an <b>edge</b> or <b>corner</b>; drag an edge's <b>middle dot</b> or <b>double-click</b> it to split<br><br>
<b>View</b><br>
<b>Ctrl+wheel</b> zoom · <b>Ctrl+= / −</b> ±5% · <b>Ctrl+0</b> 100%<br>
<b>Space+drag</b> pan · <b>F</b> fit to screen<br>
<b>G</b> snap · <b>T</b> dates · <b>Shift+T</b> people on boxes<br>
<b>Ctrl+1 / 2 / 3</b> flowchart / Gantt / Tasks<br>
<b>Ctrl+F</b> search tasks · <b>Filter</b> by progress, due, priority, people, labels, section<br><br>
<b>Gantt</b><br>
<b>Shift+drag</b> select tasks, then drag one to move them all<br>
<b>Alt+↑ ↓</b> or drag rows to reorder<br>
Click a link line + <b>Del</b> to delete it<br>
<b>Ctrl+Shift+= / −</b> bigger / smaller text (<b>Ctrl+Shift+0</b> reset)<br>
<b>◀ Month ▶</b> one month at a time · Tasks → <b>Calendar</b> to drag tasks to new days<br><br>
<b>File</b><br>
<b>Ctrl+N / O / S</b> new / open / save · <b>Ctrl+E</b> export PDF/SVG<br>
<b>Ctrl+Shift+N</b> new window · <b>Ctrl+W</b> close window<br>
<b>Ctrl+Shift+P</b> people · <b>Ctrl+,</b> board settings<br><br>
<b>Tasks page (Ctrl+3)</b><br>
<b>List</b> · <b>Board</b> (drag cards between columns) · <b>Calendar</b> · <b>Sprints</b><br>
Tick a card's circle to complete it · double-click a calendar day to add a task<br><br>
<b>Sharing</b><br>
File → Sharing → <b>Share via a shared folder…</b> (OneDrive, Teams…)<br>
<b>F5</b> sync now · <b>My tasks</b> beside the search box<br><br>
<b>F1</b> shows every shortcut.
"""


SHORTCUTS_HTML = """
<h3>Flowchart</h3>
<table cellspacing=4>
<tr><td><b>B</b></td><td>New box (medium) at the mouse — start typing straight away</td></tr>
<tr><td><b>1 2 3 4</b></td><td>New small / medium / large / wide box</td></tr>
<tr><td><b>N</b></td><td>New sticky note</td></tr>
<tr><td><b>Ctrl+G</b></td><td>Boundary (sub-section) around the selection, or an empty one at the mouse</td></tr>
<tr><td><b>Shift+B</b></td><td>New box below the selected one, already linked</td></tr>
<tr><td><b>Shift+R</b></td><td>New box to the right of the selected one, already linked</td></tr>
<tr><td><b>+ on a box side</b></td><td>Hover a box and click a side's +: links to the box next to it on that side, or makes a new same-size linked box there (Shift+click always makes a new one)</td></tr>
<tr><td><b>Ctrl+arrow key</b></td><td>Same as clicking that side's + on the selected box (add Shift to force a new box)</td></tr>
<tr><td><b>A</b></td><td>Arrow tool on/off — drag from one box to another</td></tr>
<tr><td><b>L</b></td><td>Link selected boxes in the order you clicked them</td></tr>
<tr><td><b>C</b></td><td>Colour menu (then 1–9)</td></tr>
<tr><td><b>Enter / F2</b></td><td>Edit text of the selected box</td></tr>
<tr><td><b>Esc / Ctrl+Enter</b></td><td>Finish typing</td></tr>
<tr><td><b>Del</b></td><td>Delete selection</td></tr>
<tr><td><b>Ctrl+D</b></td><td>Duplicate selection</td></tr>
<tr><td><b>X</b></td><td>Tick the selected tasks off (or un-tick them). Clicking the circle on a box does the same.</td></tr>
<tr><td><b>Ctrl+C / Ctrl+X</b></td><td>Copy / cut the selection: pastes into any Flowboard window, or into Word, PowerPoint or Outlook as a large, sharp picture</td></tr>
<tr><td><b>Ctrl+V</b></td><td>Paste copied items at the mouse (or just below the originals)</td></tr>
<tr><td><b>Arrow keys</b></td><td>Nudge (hold Shift for fine moves)</td></tr>
<tr><td><b>] / [</b></td><td>Bring to front / send to back (boxes, notes, boundaries and arrows)</td></tr>
<tr><td><b>Ctrl+] / Ctrl+[</b></td><td>Bring forward / send backward one step, past the next thing it overlaps</td></tr>
<tr><td><b>Alt+click</b></td><td>Pick from a list of everything under the cursor (hover to see each one); Shift+Alt+click adds to the selection</td></tr>
<tr><td><b>Double-click board</b></td><td>New box there</td></tr>
<tr><td><b>Drag an arrow</b></td><td>Hand-route it like a PCB trace: drag a straight run to slide it, drag a bend to move it</td></tr>
<tr><td><b>Double-click an arrow</b></td><td>Add a bend there (double-click a bend to remove it)</td></tr>
<tr><td><b>Shift+click</b></td><td>Add to / remove from the selection</td></tr>
<tr><td><b>Drag on empty board</b></td><td>Selection box (Shift+drag adds, Alt+drag removes) – the filter bar sets what it picks up</td></tr>
<tr><td><b>Right-click</b></td><td>Narrow the selection, or select all similar</td></tr>
<tr><td><b>Right-click a box → Highlight connections</b></td><td>Upstream in orange, downstream in green, everything else faded (Esc clears)</td></tr>
<tr><td><b>Ctrl+Shift+I</b></td><td>Invert selection</td></tr>
<tr><td><b>Ctrl+A</b></td><td>Select all (follows the selection filter)</td></tr>
<tr><td><b>Select an arrow → Line</b></td><td>Solid, dashed or dotted (boundary borders too)</td></tr>
<tr><td><b>Drag a boundary's title</b></td><td>Move it with everything inside; right-click it to make a Gantt section</td></tr>
<tr><td><b>Drag a boundary's edge / corner</b></td><td>Reshape it (edges stay straight): drag an edge's middle dot or double-click an edge to split it into two, double-click a corner to remove it</td></tr>
<tr><td><b>Esc</b></td><td>Clear a highlight; press again to deselect (works wherever the keyboard focus is)</td></tr>
<tr><td><b>Right-click a boundary → Highlight what's inside</b></td><td>Inside in blue, plus what feeds in (orange) and what it leads to (green)</td></tr>
</table>
<h3>View</h3>
<table cellspacing=4>
<tr><td><b>Ctrl+wheel</b></td><td>Zoom at the mouse</td></tr>
<tr><td><b>Ctrl+= / Ctrl+-</b></td><td>Zoom in / out 5% (also the − / + by the zoom % in the status bar)</td></tr>
<tr><td><b>Ctrl+0</b></td><td>100%</td></tr>
<tr><td><b>F</b></td><td>Fit everything on screen</td></tr>
<tr><td><b>Space+drag</b> or <b>middle-drag</b></td><td>Pan</td></tr>
<tr><td><b>Shift+wheel</b></td><td>Scroll sideways</td></tr>
<tr><td><b>G</b></td><td>Snap to grid on/off</td></tr>
<tr><td><b>T</b></td><td>Show dates on boxes on/off (each box can override)</td></tr>
<tr><td><b>Shift+T</b></td><td>Show people on boxes on/off</td></tr>
<tr><td><b>Ctrl+1 / Ctrl+2 / Ctrl+3</b></td><td>Flowchart page / Gantt page / Tasks page</td></tr>
<tr><td><b>Ctrl+F</b></td><td>Search tasks (the search and Filter menu apply to every page)</td></tr>
<tr><td><b>Ctrl+I</b></td><td>Show the properties panel</td></tr>
</table>
<h3>File</h3>
<table cellspacing=4>
<tr><td><b>Ctrl+N / Ctrl+O / Ctrl+S</b></td><td>New / Open / Save</td></tr>
<tr><td><b>Ctrl+Shift+S</b></td><td>Save as</td></tr>
<tr><td><b>Ctrl+Shift+P</b></td><td>People</td></tr>
<tr><td><b>F5</b></td><td>Sync now (a shared board)</td></tr>
<tr><td><b>PgUp / PgDn</b></td><td>Previous / next month (Tasks → Calendar)</td></tr>
<tr><td><b>Ctrl+,</b></td><td>Board settings</td></tr>
<tr><td><b>Ctrl+Shift+N / Ctrl+Shift+O</b></td><td>New window / Open a board in a new window</td></tr>
<tr><td><b>Ctrl+W</b></td><td>Close this window (Ctrl+Q quits and remembers every open board)</td></tr>
<tr><td><b>Ctrl+E</b></td><td>Export PDF or SVG</td></tr>
<tr><td><b>Ctrl+P</b></td><td>Print</td></tr>
<tr><td><b>Ctrl+Z / Ctrl+Y</b></td><td>Undo / Redo</td></tr>
</table>
<h3>Gantt</h3>
<table cellspacing=4>
<tr><td><b>Drag a bar</b></td><td>Sideways: move the task's dates · up/down: move its row</td></tr>
<tr><td><b>Drag table rows</b> / <b>Alt+↑ ↓</b></td><td>Shuffle rows (and move tasks between sections)</td></tr>
<tr><td><b>Shift+drag on the chart</b></td><td>Select every task the box touches; then drag one bar to move them all</td></tr>
<tr><td><b>Right-click a task → Highlight connections</b></td><td>Same highlight as the flowchart, shown on both pages (Esc clears)</td></tr>
<tr><td><b>Drag a bar's right end</b></td><td>Change its length</td></tr>
<tr><td><b>Double-click an empty row</b></td><td>Schedule the task from that day</td></tr>
<tr><td><b>Double-click a bar</b></td><td>Show the box on the flowchart</td></tr>
<tr><td><b>Ctrl+wheel</b></td><td>Zoom the timeline (over the table: text size)</td></tr>
<tr><td><b>Ctrl+Shift+= / −</b></td><td>Bigger / smaller Gantt text for presenting (Ctrl+Shift+0 resets)</td></tr>
<tr><td><b>Del</b> (in Start column)</td><td>Unschedule the task</td></tr>
<tr><td><b>Click a link line, then Del</b></td><td>Delete that link (and its arrow on the flowchart); right-click a link for more</td></tr>
<tr><td><b>Due column</b></td><td>Date to finish by — late tasks turn red with the overrun hatched; Del clears</td></tr>
<tr><td><b>Right-click a bar</b></td><td>Due by this day / Schedule to finish on the due date</td></tr>
</table>
"""


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard shortcuts")
        self.resize(520, 640)
        v = QVBoxLayout(self)
        t = QTextBrowser()
        t.setHtml(SHORTCUTS_HTML)
        v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


__all__ = ["PropertiesPanel", "PeopleDialog", "PeoplePicker", "SettingsDialog",
           "ShortcutsDialog", "ColorRow", "swatch_icon", "to_qdate", "from_qdate",
           "PEOPLE_COLORS"]
