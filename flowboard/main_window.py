"""Main window: tabs for the two pages, menus, shortcuts, files, autosave."""
from __future__ import annotations

import csv
import os

from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QKeySequence
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QApplication,
                               QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                               QScrollArea, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import clipboard, export
from .canvas import FlowScene, FlowView
from .gantt import GanttPage, one_line
from .sync_ui import SyncController
from .tasks import FilterBar, TasksPage
from .model import PALETTE, PRIORITIES, STATUSES, Project
from .panels import (PeopleDialog, PropertiesPanel, SettingsDialog, ShortcutsDialog,
                     swatch_icon)

APP = "Flowboard"
FILE_FILTER = "Flowboard boards (*.flow)"

# Every open board has its own window.  This list is how windows find each
# other (Window menu, "already open" checks, remembering them at quit).
WINDOWS: list["MainWindow"] = []
_quitting = False


def _same_file(a, b) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def window_for(path):
    """The window that already has this board open, if any."""
    return next((w for w in WINDOWS if _same_file(w.project.path, path)), None)


def open_window(path=None, near=None) -> "MainWindow":
    """Open a board (or an empty one) in a new window, offset from `near`."""
    w = MainWindow(path, restore_last=False)
    if near is not None:
        w.resize(near.size())
        w.move(near.pos() + QPoint(32, 32))
    w.show()
    w.raise_()
    w.activateWindow()
    return w


def start_windows(path=None) -> list:
    """At start-up: the board given on the command line, otherwise every
    board that was open when Flowboard was last quit."""
    qs = QSettings(APP, APP)
    if path:
        paths = [path]
    else:
        saved = qs.value("session_files", []) or []
        if isinstance(saved, str):
            saved = [saved]
        paths = [p for p in saved if p and os.path.exists(p)]
        last = qs.value("last_file")
        if not paths and last and os.path.exists(last):
            paths = [last]
    windows, prev = [], None
    for p in paths or [None]:
        prev = open_window(p, near=prev)
        windows.append(prev)
    return windows


def quit_all() -> bool:
    """File → Quit: close every window (each asks about unsaved work) and
    remember which boards were open, so they come back next time."""
    global _quitting
    paths = [w.project.path for w in WINDOWS if w.project.path]
    _quitting = True
    try:
        for w in list(WINDOWS):
            if not w.close():
                return False          # someone pressed Cancel: stop quitting
    finally:
        _quitting = False
    QSettings(APP, APP).setValue("session_files", paths)
    return True


class MainWindow(QMainWindow):
    def __init__(self, path: str | None = None, restore_last: bool = True):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose)
        WINDOWS.append(self)
        self.qsettings = QSettings(APP, APP)
        self.project = Project()
        self.scene = FlowScene(self.project)
        self.view = FlowView(self.scene)
        self.gantt = GanttPage(self.project)
        self.tasks = TasksPage(self.project)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.view, "Flowchart")
        self.tabs.addTab(self.gantt, "Gantt chart")
        self.tabs.addTab(self.tasks, "Tasks")
        self.tabs.currentChanged.connect(self._tab_changed)
        # one search / filter bar above all the pages
        self.filter_bar = FilterBar(self.project)
        self.filter_bar.changed.connect(lambda _f: self.apply_filter())
        self.project.changed.connect(self._filter_timer_start)
        central = QWidget()
        cv = QVBoxLayout(central)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self.filter_bar)
        cv.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self.panel = PropertiesPanel(self.project, self.scene)
        scroll = QScrollArea()
        scroll.setWidget(self.panel)
        scroll.setWidgetResizable(True)
        self.dock = QDockWidget("Properties")
        self.dock.setObjectName("properties")
        self.dock.setWidget(scroll)
        self.dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.dock.setMinimumWidth(290)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)

        # flowchart zoom: −  100%  +   (each click is 5 percentage points)
        self.zoom_minus = QToolButton()
        self.zoom_minus.setText("−")
        self.zoom_minus.setToolTip("Zoom out 5% (Ctrl+−)")
        self.zoom_minus.setAutoRaise(True)
        self.zoom_minus.setAutoRepeat(True)          # hold to keep zooming
        self.zoom_minus.clicked.connect(lambda: self.view.zoom_out())
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(42)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_label.setToolTip("Flowchart zoom – double-click the board's empty space "
                                   "for a box; Ctrl+0 for 100%, F to fit")
        self.zoom_plus = QToolButton()
        self.zoom_plus.setText("+")
        self.zoom_plus.setToolTip("Zoom in 5% (Ctrl+=)")
        self.zoom_plus.setAutoRaise(True)
        self.zoom_plus.setAutoRepeat(True)
        self.zoom_plus.clicked.connect(lambda: self.view.zoom_in())
        for w in (self.zoom_minus, self.zoom_label, self.zoom_plus):
            self.statusBar().addPermanentWidget(w)

        self._build_actions()

        # wiring between pages ------------------------------------------------
        self.panel.manage_people.connect(self.manage_people)
        self.gantt.show_on_flowchart.connect(self.show_on_flowchart)
        self.tasks.show_on_flowchart.connect(self.show_on_flowchart)
        self.tasks.message.connect(self.status)
        self.tasks.sprints.show_sprint_tasks.connect(self.show_sprint_tasks)
        self.sync = SyncController(self)          # shared-folder sync (File → Sharing)
        self.sync.add_menu(self._sync_menu)
        self.apply_filter()
        self.gantt.place_on_flowchart.connect(self.place_on_flowchart)
        # one connection highlight, shown on both pages
        self.scene.highlight_changed.connect(lambda: self.gantt.set_highlight(self.scene.highlight))
        self.gantt.highlight_requested.connect(
            lambda nid, up, down, direct, loops: self.scene.highlight_connections(
                nid, up=up, down=down, direct=direct, loops=loops))
        self.gantt.clear_highlight_requested.connect(self.scene.clear_highlight)
        self.gantt.message.connect(self.status)
        self.scene.message.connect(self.status)
        self.scene.edge_double_clicked.connect(lambda _: self.panel.focus_label())
        self.scene.selectionChanged.connect(self._flow_selection)
        self.scene.connect_mode_changed.connect(self.a_connect.setChecked)
        self.view.zoom_changed.connect(lambda z: self.zoom_label.setText(f"{z * 100:.0f}%"))
        self.project.dirty_changed.connect(lambda _: self._update_title())
        self.project.changed.connect(self._changed)
        self.project.overlap_set.connect(self._overlap_message)

        # autosave: once a board has a file name, changes are saved ~1.5 s later
        self.autosave = QTimer(self, singleShot=True, interval=1500)
        self.autosave.timeout.connect(self._autosave)

        geo = self.qsettings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        else:
            self.resize(1400, 860)

        if not path and restore_last:
            path = self.qsettings.value("last_file")
        if path and os.path.exists(path):
            self._open_path(path)
        self._update_title()
        self._changed()
        QTimer.singleShot(0, self.view.zoom_fit)

    # ================================================================ actions
    def _act(self, menu: QMenu, text, shortcut=None, slot=None, board_only=False,
             checkable=False, tip=None) -> QAction:
        """Create a menu item.  board_only shortcuts (single letters) only work
        while the flowchart has keyboard focus, so they never steal typing."""
        a = QAction(text, self)
        if shortcut:
            a.setShortcuts(shortcut if isinstance(shortcut, list) else [QKeySequence(shortcut)])
        if board_only:
            a.setShortcutContext(Qt.WidgetShortcut)
            self.view.addAction(a)
        else:
            self.addAction(a)
        a.setCheckable(checkable)
        if tip:
            a.setStatusTip(tip)
        if slot:
            a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _build_actions(self):
        mb = self.menuBar()
        S = self.scene

        f = mb.addMenu("&File")
        self._act(f, "&New board", "Ctrl+N", self.new_board)
        self._act(f, "New &window", "Ctrl+Shift+N", lambda: open_window(near=self),
                  tip="Another window with an empty board – work on several boards at once")
        self._act(f, "&Open…", "Ctrl+O", self.open_board)
        self._act(f, "Open in new w&indow…", "Ctrl+Shift+O", self.open_in_new_window)
        self.recent_menu = f.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._fill_recent()
        self._act(f, "&Save", "Ctrl+S", self.save)
        self._act(f, "Save &as…", "Ctrl+Shift+S", self.save_as)
        self._sync_menu = f.addMenu("S&haring")        # filled in by SyncController
        f.addSeparator()
        self._act(f, "&Export PDF / SVG…", "Ctrl+E", self.export)
        self._act(f, "&Print…", "Ctrl+P", self.print_)
        self._act(f, "Export tasks to &CSV (Excel)…", None, self.export_csv)
        f.addSeparator()
        self._act(f, "&Close window", "Ctrl+W", self.close)
        self._act(f, "&Quit", "Ctrl+Q", quit_all)

        e = mb.addMenu("&Edit")
        self.a_undo = self._act(e, "&Undo", "Ctrl+Z", self.project.undo)
        self.a_redo = self._act(e, "&Redo", [QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")],
                                self.project.redo)
        e.addSeparator()
        self._act(e, "Edit &text", [QKeySequence("F2"), QKeySequence("Return")], self.edit_text,
                  board_only=True)
        self._act(e, "&Delete", [QKeySequence("Delete"), QKeySequence("Backspace")],
                  S.delete_selected, board_only=True)
        self._act(e, "Cu&t", "Ctrl+X", self.cut, board_only=True)
        self._act(e, "&Copy (also as a large picture for Word / PowerPoint)", "Ctrl+C", self.copy,
                  board_only=True)
        self._act(e, "&Paste", "Ctrl+V", self.paste, board_only=True)
        self._act(e, "D&uplicate", "Ctrl+D", S.duplicate_selected, board_only=True)
        self._act(e, "&Deselect / clear highlight", "Esc", self.escape)
        self._act(e, "Select &all (follows the selection filter)", "Ctrl+A",
                  lambda: S.select_where(lambda it: self.view.filter.accepts(self.project, it)),
                  board_only=True)
        sel = e.addMenu("Selec&t")
        self._act(sel, "All boxes", None, lambda: S.select_where(
            lambda it: getattr(it, "node_id", None) in self.project.nodes
            and self.project.nodes[it.node_id].kind == "box"))
        self._act(sel, "All notes", None, lambda: S.select_where(
            lambda it: getattr(it, "node_id", None) in self.project.nodes
            and self.project.nodes[it.node_id].kind == "note"))
        self._act(sel, "All arrows", None, lambda: S.select_where(lambda it: hasattr(it, "edge_id")))
        self._act(sel, "Invert selection", "Ctrl+Shift+I", S.invert_selection, board_only=True)
        self._act(sel, "Show selection filter bar", None,
                  lambda on: self.view.filter_bar.setVisible(on), checkable=True).setChecked(True)
        e.addSeparator()
        self._act(e, "Bring to &front", "]", lambda: S.arrange("front"), board_only=True)
        self._act(e, "Bring for&ward", "Ctrl+]", lambda: S.arrange("forward"), board_only=True)
        self._act(e, "Send back&ward", "Ctrl+[", lambda: S.arrange("backward"), board_only=True)
        self._act(e, "Send to &back", "[", lambda: S.arrange("back"), board_only=True)
        e.addSeparator()
        self._act(e, "Make Gantt &sections from selected boxes", None, self.sections_from_selection,
                  tip="Each selected heading box becomes a Gantt section holding every box below it")
        self._act(e, "Take selected boxes off the flowchart (keep in Gantt)", None,
                  self.take_off_board)
        e.addSeparator()
        self._act(e, "&People…", "Ctrl+Shift+P", self.manage_people)
        self._act(e, "&Labels…", None, self.manage_labels)
        self._act(e, "Tic&k off / un-tick", "X", self.toggle_done, board_only=True,
                  tip="Mark the selected tasks complete (or not)")
        self._act(e, "Board &settings…", "Ctrl+,", lambda: SettingsDialog(self.project, self).exec())

        ins = mb.addMenu("&Insert")
        self._act(ins, "&Box", "B", lambda: S.add_node("box", "M"), board_only=True)
        self._act(ins, "Small box", "1", lambda: S.add_node("box", "S"), board_only=True)
        self._act(ins, "Medium box", "2", lambda: S.add_node("box", "M"), board_only=True)
        self._act(ins, "Large box", "3", lambda: S.add_node("box", "L"), board_only=True)
        self._act(ins, "Wide box", "4", lambda: S.add_node("box", "W"), board_only=True)
        self._act(ins, "&Note", "N", lambda: S.add_node("note"), board_only=True)
        self._act(ins, "Boundary / sub-section", "Ctrl+G", lambda: S.add_frame(), board_only=True,
                  tip="A labelled frame around the selected boxes (or an empty one at the mouse)")
        ins.addSeparator()
        self._act(ins, "Linked box &below", "Shift+B", lambda: S.add_child("down"), board_only=True)
        self._act(ins, "Linked box to the &right", "Shift+R", lambda: S.add_child("right"),
                  board_only=True)
        ins.addSeparator()
        self.a_connect = self._act(ins, "&Arrow tool", "A",
                                   lambda on: S.set_connect_mode(on), board_only=True,
                                   checkable=True)
        self._act(ins, "&Link selected boxes in order", "L", S.link_selected, board_only=True)

        fmt = mb.addMenu("F&ormat")
        self._act(fmt, "&Colour…", "C", self.colour_menu, board_only=True)
        for key, name in [("S", "Small"), ("M", "Medium"), ("L", "Large"), ("W", "Wide")]:
            self._act(fmt, f"Make {name.lower()}", None, lambda _=False, k=key: S.set_size(k))

        v = mb.addMenu("&View")
        self._act(v, "Zoom &in", [QKeySequence("Ctrl+="), QKeySequence("Ctrl++")], self.zoom_in)
        self._act(v, "Zoom &out", "Ctrl+-", self.zoom_out)
        self._act(v, "&Actual size (100%)", "Ctrl+0", self.view.zoom_actual)
        self._act(v, "&Fit to screen", "F", self.view.zoom_fit, board_only=True)
        v.addSeparator()
        self.a_snap = self._act(v, "Snap to &grid", "G",
                                lambda on: self.project.set_settings(undoable=False, snap=on),
                                board_only=True, checkable=True)
        self.a_sched = self._act(v, "Show &dates on boxes", "T",
                                 lambda on: self.project.set_settings(undoable=False, show_schedule=on),
                                 board_only=True, checkable=True,
                                 tip="Boxes set to Show or Hide in their side panel ignore this")
        self.a_people = self._act(v, "Show &people on boxes", "Shift+T",
                                  lambda on: self.project.set_settings(undoable=False, show_people=on),
                                  board_only=True, checkable=True)
        self.a_ticks = self._act(v, "Show tic&k boxes, priority and labels on boxes", None,
                                 lambda on: self.project.set_settings(undoable=False, show_ticks=on),
                                 checkable=True)
        style = v.addMenu("Date st&yle on boxes")
        self.a_style_range = self._act(style, "1 Dec → 7 Dec", None,
                                       lambda: self.project.set_settings(undoable=False,
                                                                         box_date_style="range"),
                                       checkable=True)
        self.a_style_lab = self._act(style, "Start 1 Dec · End 7 Dec", None,
                                     lambda: self.project.set_settings(undoable=False,
                                                                       box_date_style="labelled"),
                                     checkable=True)
        v.addSeparator()
        self._act(v, "Bigger Gantt text", [QKeySequence("Ctrl+Shift+="), QKeySequence("Ctrl+Shift++")],
                  lambda: self.gantt.text_step(1))
        self._act(v, "Smaller Gantt text", [QKeySequence("Ctrl+Shift+-"), QKeySequence("Ctrl+Shift+_")],
                  lambda: self.gantt.text_step(-1))
        self._act(v, "Normal Gantt text size", "Ctrl+Shift+0", lambda: self.gantt.set_text_size(1.0))
        v.addSeparator()
        self._act(v, "&Flowchart page", "Ctrl+1", lambda: self.tabs.setCurrentIndex(0))
        self._act(v, "G&antt page", "Ctrl+2", lambda: self.tabs.setCurrentIndex(1))
        self._act(v, "&Tasks page", "Ctrl+3", lambda: self.tabs.setCurrentWidget(self.tasks))
        self._act(v, "&Search tasks", "Ctrl+F", self.focus_search)
        self._act(v, "Show properties &panel", "Ctrl+I", lambda: self.dock.show())

        self.window_menu = mb.addMenu("&Window")
        self.window_menu.aboutToShow.connect(self._fill_window_menu)
        self._fill_window_menu()

        h = mb.addMenu("&Help")
        self._act(h, "&Keyboard shortcuts", "F1", lambda: ShortcutsDialog(self).exec())

    # ============================================================ commands
    def status(self, msg: str):
        if msg:
            self.statusBar().showMessage(msg, 6000)

    # ------------------------------------------------------ copy and paste
    def copy(self) -> int:
        if self.scene.is_editing_text():
            return 0
        n = clipboard.copy_selection(self.scene)
        self._pastes = 0
        if n:
            self.status(f"Copied {n} item(s). Ctrl+V pastes them on any board; "
                        "in Word or PowerPoint they paste as a picture.")
        else:
            self.status("Select boxes, notes or boundaries to copy.")
        return n

    def cut(self):
        if self.copy():
            S = self.scene
            nodes, edges = clipboard.chosen_items(S)
            self.project.delete(nodes, edges | set(S.selected_edge_ids()))

    def paste(self):
        if self.scene.is_editing_text():
            return
        if not clipboard.can_paste():
            self.status("Nothing to paste. Copy some flowchart items first (Ctrl+C).")
            return
        v = self.view
        pos = v.viewport().mapFromGlobal(QCursor.pos())
        self._pastes = getattr(self, "_pastes", 0) + 1
        at = v.mapToScene(pos) if v.viewport().rect().contains(pos) else None
        new = clipboard.paste(self.scene, at, offset=30 * self._pastes)
        self.status(f"Pasted {len(new)} item(s).")

    def edit_text(self):
        ids = self.scene.selected_node_ids()
        if len(ids) == 1:
            self.scene.start_text_edit(self.scene.node_items[ids[0]])

    def colour_menu(self):
        m = QMenu(self)
        for i, (name, col) in enumerate(PALETTE):
            m.addAction(swatch_icon(col), f"&{i + 1}  {name}", lambda c=col: self.scene.set_color(c))
        m.addSeparator()

        def more():
            from PySide6.QtWidgets import QColorDialog
            c = QColorDialog.getColor(parent=self)
            if c.isValid():
                self.scene.set_color(c.name().upper())
        m.addAction("More colours…", more)
        m.exec(QCursor.pos())

    def zoom_in(self):
        if self.tabs.currentIndex() == 0:
            self.view.zoom_in()
        else:
            self.gantt._zoom_step(1)

    def zoom_out(self):
        if self.tabs.currentIndex() == 0:
            self.view.zoom_out()
        else:
            self.gantt._zoom_step(-1)

    def manage_people(self):
        PeopleDialog(self.project, self).exec()

    # ---------------------------------------------------- search / filter
    def _filter_timer_start(self):
        if not hasattr(self, "_filter_timer"):
            self._filter_timer = QTimer(self)
            self._filter_timer.setSingleShot(True)
            self._filter_timer.setInterval(40)
            self._filter_timer.timeout.connect(self.apply_filter)
        if self.filter_bar.filter.active():
            self._filter_timer.start()        # a task may have started or stopped matching
        else:
            self.filter_bar.set_count(0, len(self.project.task_ids()))

    def apply_filter(self):
        """Apply the search / filter bar to all three pages."""
        f = self.filter_bar.filter
        total = len(self.project.task_ids())
        if not f.active():
            ids = None
            self.filter_bar.set_count(total, total)
        else:
            ids = f.apply(self.project)
            self.filter_bar.set_count(len(ids), total)
        self.gantt.set_visible(ids)
        self.scene.set_filter_ids(ids)
        self.tasks.set_visible(ids)

    def show_sprint_tasks(self, sid: int):
        """Filter every page to one sprint and show its board."""
        self.filter_bar.set_filter(self.filter_bar.filter.copy(sprints={sid}))
        self.tasks.view_buttons.button(1).setChecked(True)
        self.tasks._view_changed(1)
        self.tasks._set_group("status")

    def focus_search(self):
        self.filter_bar.search.setFocus()
        self.filter_bar.search.selectAll()

    def show_on_flowchart(self, nid: int):
        self.tabs.setCurrentIndex(0)
        self.scene.select_ids([nid])
        item = self.scene.node_items.get(nid)
        if item:
            self.view.centerOn(item.scene_rect().center())
        self.view.setFocus()

    def _overlap_message(self, src, dst, days):
        p = self.project
        name = lambda i: " ".join(p.nodes[i].text.split())[:40] or f"#{i}"
        self.status(f"⧉ “{name(dst)}” now overlaps “{name(src)}” by {days} working day(s) – kept and "
                    "flagged. Right-click it in the Gantt to remove the overlap, or make the link parallel.")

    def place_on_flowchart(self, ids):
        n = self.scene.place_on_board(ids)
        if not n:
            return
        self.tabs.setCurrentIndex(0)
        r = None
        for i in ids:
            item = self.scene.node_items.get(i)
            if item:
                r = item.sceneBoundingRect() if r is None else r | item.sceneBoundingRect()
        if r is not None:
            vp = self.view.viewport().rect()
            z = min(1.0, vp.width() / (r.width() + 200), vp.height() / (r.height() + 200))
            self.view.set_zoom(z)
            self.view.centerOn(r.center())
        self.status(f"Put {n} task(s) on the flowchart, laid out by their links. "
                    "Ctrl+Z puts them back.")

    def sections_from_selection(self):
        ids = [i for i in self.scene.selected_node_ids() if self.project.nodes[i].kind == "box"]
        if not ids:
            QMessageBox.information(
                self, APP, "Select the heading boxes first (Shift+click several).\n\n"
                "Each one becomes a Gantt section named after it, and every box that its "
                "arrows lead to becomes part of that section.")
            return
        n = self.project.sections_from_headings(ids)
        self.status(f"Made {len(ids)} section(s) holding {n} task(s). "
                    "The heading boxes were taken out of the Gantt. Ctrl+Z to undo.")
        self.tabs.setCurrentIndex(1)

    def take_off_board(self):
        ids = [i for i in self.scene.selected_node_ids() if self.project.nodes[i].kind == "box"]
        if ids:
            self.project.update_many({i: {"on_flow": False, "in_gantt": True} for i in ids})
            self.status(f"{len(ids)} box(es) now live only in the Gantt chart (Ctrl+Z to undo).")

    def _flow_selection(self):
        try:
            ids = self.scene.selected_node_ids()
        except RuntimeError:
            return
        if len(ids) == 1:
            self.gantt.select_node(ids[0])

    def _tab_changed(self, i):
        self.dock.setVisible(i == 0)
        for w in (self.zoom_minus, self.zoom_label, self.zoom_plus):
            w.setVisible(i == 0)                 # flowchart zoom only matters there
        if i == 0:
            self.view.setFocus()
        self.scene.set_connect_mode(False)

    def _changed(self):
        self.a_undo.setEnabled(self.project.can_undo())
        self.a_redo.setEnabled(self.project.can_redo())
        self.a_snap.setChecked(self.project.settings.snap)
        s = self.project.settings
        self.a_sched.setChecked(s.show_schedule)
        self.a_people.setChecked(s.show_people)
        self.a_ticks.setChecked(s.show_ticks)
        self.a_style_range.setChecked(s.box_date_style == "range")
        self.a_style_lab.setChecked(s.box_date_style == "labelled")
        if self.project.path and self.project.dirty:
            self.autosave.start()
        self._update_title()

    def _update_title(self):
        name = os.path.basename(self.project.path) if self.project.path else "Unsaved board"
        star = " *" if self.project.dirty else ""
        if getattr(self, "sync", None) is not None and self.sync.active:
            name += " (shared)"
        self.setWindowTitle(f"{name}{star} — {self.project.settings.title} — {APP}")

    # =============================================================== files
    def _autosave(self):
        if self.sync.active:
            self.sync.push()
            return
        if self.project.path and self.project.dirty:
            try:
                self.project.save()
                self.statusBar().showMessage("Saved", 1500)
            except OSError as err:
                self.status(f"Autosave failed: {err}")

    def _confirm_discard(self) -> bool:
        """Before closing/replacing an unsaved board. True = carry on."""
        if not self.project.dirty:
            return True
        if self.project.path:
            self._autosave()
            return True
        if not self.project.nodes:
            return True
        r = QMessageBox.question(self, APP, "This board hasn't been saved yet. Save it now?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_as()
        return r == QMessageBox.Discard

    def new_board(self):
        if self._confirm_discard():
            self.sync.stop()
            self.project.new()
            self.qsettings.remove("last_file")
            self.view.zoom_actual()
            self.view.centerOn(0, 0)

    def open_board(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open board", self._folder(), FILE_FILTER)
        if path:
            self.open_here(path)

    def open_here(self, path):
        """Open a board in this window – or just switch to it if another
        window already has it open."""
        other = window_for(path)
        if other is not None and other is not self:
            other.bring_to_front()
            return other
        if self._confirm_discard():
            self._open_path(path)
            self.view.zoom_fit()
        return self

    def open_in_new_window(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open board in new window", self._folder(),
                                                  FILE_FILTER)
            if not path:
                return None
        other = window_for(path)
        if other is not None:
            other.bring_to_front()
            return other
        w = open_window(path, near=self)
        w.view.zoom_fit()
        return w

    def manage_labels(self):
        from .tracking import LabelsDialog
        LabelsDialog(self.project, self).exec()

    def toggle_done(self):
        """X: tick the selected tasks off, or un-tick them if they're all done."""
        p = self.project
        if self.tabs.currentWidget() is self.view:
            ids = self.scene.selected_node_ids()
        else:
            ids = self.gantt.selected_task_ids()
        ids = [i for i in ids if i in p.nodes and p.nodes[i].kind == "box"]
        if ids:
            p.set_done(ids, not all(p.nodes[i].done for i in ids))

    def escape(self):
        """Esc, wherever the keyboard focus is in this window: finish what's
        in progress first, then clear a highlight, then deselect."""
        S = self.scene
        if self.tabs.currentWidget() is self.view:
            if S.is_editing_text():
                S.finish_text_edit(force=True)
            elif S.connect_mode:
                S.set_connect_mode(False)
            elif S.highlight:
                S.clear_highlight()
            else:
                S.clearSelection()
            return
        if self.tabs.currentWidget() is self.tasks:
            t = self.tasks
            if t.table.state() == QAbstractItemView.EditingState:
                ed = QApplication.focusWidget()
                if ed is not None:
                    t.table.closeEditor(ed, QAbstractItemDelegate.RevertModelCache)
                t.table.setFocus()
                return
            t.table.clearSelection()
            for col in t.columns:
                col.clearSelection()
            t.selected = []
            t.refresh()
            return
        g = self.gantt
        if g.table.state() == QAbstractItemView.EditingState:   # Esc cancels typing in a cell
            ed = QApplication.focusWidget()
            if ed is not None:
                g.table.closeEditor(ed, QAbstractItemDelegate.RevertModelCache)
            g.table.setFocus()
            return
        if g.chart.selected_link:
            g.chart.selected_link = None
            g.chart.update()
        elif g.chart.highlight:
            S.clear_highlight()
        else:
            g.table.selectionModel().clearSelection()

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _fill_window_menu(self):
        m = self.window_menu
        m.clear()
        m.addAction("New window\tCtrl+Shift+N", lambda: open_window(near=self))
        m.addAction("Close window\tCtrl+W", self.close)
        m.addSeparator()
        for k, w in enumerate(WINDOWS):
            try:
                name = os.path.basename(w.project.path) if w.project.path else "Unsaved board"
                star = " *" if w.project.dirty else ""
                a = m.addAction(f"&{k + 1}  {name}{star} — {w.project.settings.title}",
                                w.bring_to_front)
            except RuntimeError:       # a window that is closing
                continue
            a.setCheckable(True)
            a.setChecked(w is self)

    def _open_path(self, path):
        try:
            self.sync.stop()
            self.project.open(path)
            self.qsettings.setValue("last_file", path)
            self._remember(path)
            self.sync.attach_if_shared(path)
        except Exception as err:   # corrupt or wrong file – tell the user, keep running
            QMessageBox.warning(self, APP, f"Couldn't open {path}:\n\n{err}\n\n"
                                "If the file is damaged, try the .flow.bak copy next to it.")

    def save(self) -> bool:
        if self.sync.active:                       # shared: edits go to my changes file
            self.sync.push()
            self.status("Saved to the shared folder")
            return True
        if not self.project.path:
            return self.save_as()
        try:
            self.project.save()
            self.status("Saved")
            return True
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't save:\n{err}")
            return False

    def save_as(self) -> bool:
        base = "".join(c for c in self.project.settings.title if c.isalnum() or c in " -_").strip()
        path, _ = QFileDialog.getSaveFileName(self, "Save board",
                                              os.path.join(self._folder(), (base or "board") + ".flow"),
                                              FILE_FILTER)
        if not path:
            return False
        if not path.lower().endswith(".flow"):
            path += ".flow"
        if self.sync.active:                       # a private copy: this window leaves the share
            self.sync.stop()
        try:
            self.project.save(path)
        except OSError as err:
            QMessageBox.warning(self, APP, f"Couldn't save:\n{err}")
            return False
        self.qsettings.setValue("last_file", path)
        self._remember(path)
        self._update_title()
        self.status(f"Saved to {path}")
        return True

    # ----------------------------------------------------------- recent files
    MAX_RECENT = 12

    def recent_files(self) -> list[str]:
        files = self.qsettings.value("recent_files", []) or []
        if isinstance(files, str):          # QSettings returns a bare string for one item
            files = [files]
        return [f for f in files if f]

    def _remember(self, path: str):
        path = os.path.abspath(path)
        files = [f for f in self.recent_files() if os.path.normcase(f) != os.path.normcase(path)]
        self.qsettings.setValue("recent_files", [path] + files[:self.MAX_RECENT - 1])
        self._fill_recent()

    def _fill_recent(self):
        """File → Open recent: newest first, Ctrl+Shift+1…9 for the top nine.
        Boards that have been moved or deleted are shown greyed out."""
        m = self.recent_menu
        m.clear()
        files = self.recent_files()
        if not files:
            a = m.addAction("(no recent boards)")
            a.setEnabled(False)
            return
        for k, path in enumerate(files):
            name = os.path.basename(path)
            label = f"&{k + 1}  {name}" if k < 9 else name
            a = m.addAction(label, lambda p=path: self.open_recent(p))
            a.setToolTip(path)
            a.setStatusTip(path)
            if k < 9:
                a.setShortcut(QKeySequence(f"Ctrl+Shift+{k + 1}"))
            if not os.path.exists(path):
                a.setText(label + "   (missing)")
                a.setEnabled(False)
            elif self.project.path and os.path.normcase(os.path.abspath(self.project.path)) == \
                    os.path.normcase(path):
                a.setCheckable(True)
                a.setChecked(True)
        m.setToolTipsVisible(True)
        m.addSeparator()
        if any(not os.path.exists(f) for f in files):
            m.addAction("Remove missing boards", self._prune_recent)
        m.addAction("Clear list", self._clear_recent)

    def _clear_recent(self):
        self.qsettings.setValue("recent_files", [])
        self._fill_recent()

    def _prune_recent(self):
        self.qsettings.setValue("recent_files", [f for f in self.recent_files() if os.path.exists(f)])
        self._fill_recent()

    def open_recent(self, path: str):
        if not os.path.exists(path):
            QMessageBox.warning(self, APP, f"{path}\n\nisn't there any more (moved or deleted).")
            self._prune_recent()
            return
        self.open_here(path)

    def _folder(self) -> str:
        if self.project.path:
            return os.path.dirname(self.project.path)
        return self.qsettings.value("folder", os.path.expanduser("~"))

    def export(self):
        current = "flow" if self.tabs.currentIndex() == 0 else "gantt"
        dlg = export.ExportDialog(self.project, current, parent=self,
                                   focus=self._export_focus())
        if not dlg.exec():
            return
        opts, fmt = dlg.options(), dlg.format()
        path = export.ask_export_path(self, self.project, opts, fmt, self._folder())
        if not path:
            return
        try:
            if fmt == "pdf":
                n = export.export_pdf(path, opts, self.project, self.scene)
                self.status(f"Exported {n} page(s) to {path}")
            else:
                export.export_svg(path, opts, self.project, self.scene)
                self.status(f"Exported {path}")
        except OSError as err:
            QMessageBox.warning(self, APP, f"Export failed:\n{err}")

    def _export_focus(self):
        """Items for "export only these": the highlight, or the selection."""
        tasks = self.gantt.selected_task_ids() if self.tabs.currentIndex() == 1 else ()
        return export.focus_items(self.scene, tasks)

    def print_(self):
        current = "flow" if self.tabs.currentIndex() == 0 else "gantt"
        dlg = export.ExportDialog(self.project, current, printing=True, parent=self,
                                   focus=self._export_focus())
        if not dlg.exec():
            return
        printer = QPrinter(QPrinter.HighResolution)
        if QPrintDialog(printer, self).exec():
            n = export.print_pages(printer, dlg.options(), self.project, self.scene)
            self.status(f"Sent {n} page(s) to the printer")

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export tasks", os.path.join(
            self._folder(), "tasks.csv"), "CSV files (*.csv)")
        if not path:
            return
        p = self.project
        order, _ = p.task_order()
        deps = p.dependencies()
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:   # utf-8-sig opens cleanly in Excel
            w = csv.writer(fh)
            w.writerow(["ID", "Section", "Task", "On flowchart", "People", "Start", "End",
                        "Working days", "Due", "Days to spare", "Done %", "Depends on",
                        "Progress", "Completed on", "Priority", "Labels", "Sprint", "Checklist",
                        "Notes"])
            sec_rank = {s.id: k for k, s in enumerate(p.ordered_sections())}
            order = sorted(order, key=lambda i: sec_rank.get(p.nodes[i].section, -1))
            for nid in order:
                n = p.nodes[nid]
                end = p.end_date(nid)
                sec = p.sections.get(n.section)
                w.writerow([nid, sec.name if sec else "", one_line(n.text),
                            "yes" if n.on_flow else "no", ", ".join(p.person_names(n.people)),
                            n.start.isoformat() if n.start else "", end.isoformat() if end else "",
                            n.duration, n.deadline.isoformat() if n.deadline else "",
                            "" if p.slack(nid) is None else p.slack(nid), n.progress,
                            "; ".join(one_line(p.nodes[s].text) for s, d in deps if d == nid),
                            STATUSES[n.status], n.done_on.isoformat() if n.done_on else "",
                            PRIORITIES[n.priority], ", ".join(n.labels),
                            p.sprints[n.sprint].name if n.sprint in p.sprints else "",
                            (f"{sum(1 for _, c in n.checklist if c)}/{len(n.checklist)}"
                             if n.checklist else ""), " ".join(n.notes.split())])
        self.status(f"Exported {len(order)} task(s) to {path}")

    def closeEvent(self, e):
        if not self._confirm_discard():
            e.ignore()
            return
        self.sync.stop()                           # last edits out, and "I've left"
        self.qsettings.setValue("geometry", self.saveGeometry())
        if self.project.path:
            self.qsettings.setValue("folder", os.path.dirname(self.project.path))
        if self in WINDOWS:
            WINDOWS.remove(self)
        if not WINDOWS and not _quitting:
            # closed the last window: next start reopens just this board
            self.qsettings.setValue("session_files", [self.project.path] if self.project.path else [])
        e.accept()
