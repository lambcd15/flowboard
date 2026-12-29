"""The window side of sharing (see sync.py for how merging works).

SyncController belongs to one MainWindow.  It:
  * adds File → Share via a shared folder…, Sync now, Who am I…
  * starts syncing whenever a shared board is opened
  * writes your edits a moment after you make them, and checks the folder for
    other people's every few seconds (and as soon as the folder changes)
  * waits while you're typing in a box, dragging, or have a dialog open, so a
    merge never interrupts you
  * shows who else has the board open, in the status bar
"""
from __future__ import annotations

import getpass
import os
import uuid

from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QInputDialog,
                               QLabel, QMessageBox)

from . import sync

POLL_MS = 4000          # check the folder this often
PUSH_DELAY_MS = 1200    # write my edits this long after the last one


def default_shared_folder() -> str:
    """Where OneDrive / SharePoint folders usually are."""
    for var in ("OneDriveCommercial", "OneDrive", "OneDriveConsumer"):
        if os.environ.get(var) and os.path.isdir(os.environ[var]):
            return os.environ[var]
    return os.path.expanduser("~")


class SyncController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.session: sync.SyncSession | None = None
        self.ask_who = True                        # tests switch the "who are you?" question off
        self.label = QLabel()
        self.label.setStyleSheet("color: #2563EB; padding: 0 8px;")
        self.label.hide()
        window.statusBar().addPermanentWidget(self.label)
        self.push_timer = QTimer(self, singleShot=True, interval=PUSH_DELAY_MS)
        self.push_timer.timeout.connect(self.push)
        self.poll_timer = QTimer(self, interval=POLL_MS)
        self.poll_timer.timeout.connect(self.pull)
        self.soon = QTimer(self, singleShot=True, interval=500)
        self.soon.timeout.connect(self.pull)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _: self.soon.start())
        self.watcher.fileChanged.connect(lambda _: self.soon.start())
        window.project.changed.connect(self._local_change)

    @property
    def active(self) -> bool:
        return self.session is not None

    # ----------------------------------------------------------- identity
    def actor(self) -> str:
        qs = self.w.qsettings
        a = qs.value("sync/actor")
        if not a:
            a = uuid.uuid4().hex[:10]
            qs.setValue("sync/actor", a)
        return str(a)

    def my_name(self) -> str:
        n = self.w.qsettings.value("sync/name")
        if not n:
            try:
                n = getpass.getuser()
            except Exception:  # noqa: BLE001 - any failure: just ask later
                n = "Me"
        return str(n)

    # ------------------------------------------------------------- menus
    def add_menu(self, f):
        w = self.w
        w._act(f, "S&hare via a shared folder…", None, self.share,
               tip="Put this board in a OneDrive / SharePoint / Teams folder so others can edit it")
        self.a_sync = w._act(f, "S&ync now", "F5", lambda: self.pull(force=True))
        self.a_who = w._act(f, "&Who am I…", None, self.who_am_i)
        self.a_stop = w._act(f, "Stop sharing in this window", None, self.stop_sharing_here)
        self._update_actions()

    def _update_actions(self):
        for a in (getattr(self, "a_sync", None), getattr(self, "a_who", None),
                  getattr(self, "a_stop", None)):
            if a is not None:
                a.setEnabled(self.active)

    # ---------------------------------------------------------- start/stop
    def attach_if_shared(self, path: str | None):
        """Called after a board is opened: join in if it's a shared one."""
        self.stop()
        if path and sync.is_shared(path):
            other = self.window_sharing(path)
            if other is not None:
                # one window per shared board, or both would write the same changes file
                QMessageBox.information(self.w, "Shared board",
                                        "That shared board is already open in another window.")
                other.raise_()
                other.activateWindow()
                QTimer.singleShot(0, self.w.new_board)
                return
            self.start(path)

    def window_sharing(self, path: str):
        """Another window that is already syncing this board, if any."""
        from .main_window import WINDOWS
        target = os.path.normcase(os.path.abspath(path))
        for win in WINDOWS:
            ctl = getattr(win, "sync", None)
            if win is not self.w and ctl is not None and ctl.session is not None \
                    and os.path.normcase(ctl.session.path) == target:
                return win
        return None

    def start(self, path: str):
        s = sync.SyncSession(self.w.project, path, self.actor(), self.my_name())
        board = s.board_id()
        pid = self.w.qsettings.value(f"sync/person/{board}")
        try:
            s.person = int(pid) if pid not in (None, "") else None
        except (TypeError, ValueError):
            s.person = None
        try:
            s.start()
        except Exception as err:  # noqa: BLE001 - show it and carry on unshared
            QMessageBox.warning(self.w, "Shared board", f"Couldn't read the shared folder:\n{err}")
            return
        self.session = s
        self.watcher.addPath(s.dir)
        self.poll_timer.start()
        if s.person is not None and s.person in self.w.project.people:
            self.w.filter_bar.set_me(s.person)
        elif self.ask_who:
            QTimer.singleShot(0, self.who_am_i)
        self._update_actions()
        self.update_label()
        self.w._update_title()
        self.w.status(f"Shared board: your edits sync through {os.path.dirname(path)}")

    def stop(self):
        if self.session is None:
            return
        try:
            self.session.close()
        except OSError:
            pass
        for p in self.watcher.directories() + self.watcher.files():
            self.watcher.removePath(p)
        self.poll_timer.stop()
        self.push_timer.stop()
        self.session = None
        self.w.project.id_slot = None
        self.w.filter_bar.set_me(None)
        self.label.hide()
        self._update_actions()

    def stop_sharing_here(self):
        """Keep working on a private copy instead of the shared board."""
        if not self.active:
            return
        path, _ = QFileDialog.getSaveFileName(self.w, "Save a private copy",
                                              os.path.expanduser("~"), "Flowboard (*.flow)")
        if not path:
            return
        self.stop()
        if not path.lower().endswith(".flow"):
            path += ".flow"
        self.w.project.save(path)
        self.w._update_title()
        self.w.status(f"Now editing your own copy: {path}")

    # -------------------------------------------------------------- share
    def share(self):
        w = self.w
        folder = QFileDialog.getExistingDirectory(
            w, "Choose a shared folder (OneDrive, SharePoint, Teams or a network drive)",
            default_shared_folder())
        if not folder:
            return
        name = (os.path.basename(w.project.path) if w.project.path else
                "".join(c for c in w.project.settings.title if c.isalnum() or c in " -_").strip()
                + ".flow")
        path = os.path.join(folder, name or "board.flow")
        if os.path.exists(path) and QMessageBox.question(
                w, "Share", f"{path} already exists. Replace it?") != QMessageBox.Yes:
            return
        self.share_to(path)
        QMessageBox.information(
            w, "Board shared",
            f"The board is now shared at:\n{path}\n\n"
            "Share that folder with the people you work with (for example from OneDrive or "
            "Teams). They open the .flow file in Flowboard, and everyone's edits merge "
            "automatically.\n\nThe Gantt chart, tasks, sprints and flowchart are all shared.")

    def share_to(self, path: str):
        self.stop()
        sync.SyncSession.share(self.w.project, path)
        self.w._remember(path)
        self.w.qsettings.setValue("last_file", path)
        self.start(path)

    def who_am_i(self):
        """Which person on the board is me? (for "My tasks")."""
        if not self.active:
            return
        p = self.w.project
        people = list(p.people.values())
        names = [x.name for x in people] + ["Add me as a new person…"]
        cur = next((k for k, x in enumerate(people) if x.id == self.session.person), 0)
        choice, ok = QInputDialog.getItem(self.w, "Who are you?",
                                          "Which person on this board are you?\n"
                                          "(It sets up “My tasks” and tells others who's here.)",
                                          names, cur, False)
        if not ok:
            return
        if choice == names[-1]:
            name, ok = QInputDialog.getText(self.w, "Who are you?", "Your name:", text=self.my_name())
            if not ok or not name.strip():
                return
            pid = p.add_person(name.strip()).id
        else:
            pid = people[names.index(choice)].id
            name = choice
        self.set_me(pid, name)

    def set_me(self, pid: int | None, name: str | None = None):
        s = self.session
        if s is None:
            return
        s.person = pid
        if name:
            s.name = name
            self.w.qsettings.setValue("sync/name", name)
        self.w.qsettings.setValue(f"sync/person/{s.board_id()}", "" if pid is None else pid)
        self.w.filter_bar.set_me(pid)
        s.say_here(force=True)
        self.update_label()

    # ---------------------------------------------------------- push/pull
    def _local_change(self):
        if self.active:
            self.push_timer.start()

    def push(self):
        if not self.active:
            return
        try:
            self.session.push()
        except OSError as err:
            self.w.status(f"Couldn't write to the shared folder: {err}")
        self.w._update_title()

    def busy(self) -> bool:
        """True while a merge would get in the way (typing, dragging, a dialog)."""
        w = self.w
        if QApplication.mouseButtons() != Qt.NoButton or QApplication.activeModalWidget():
            return True
        if w.scene.is_editing_text():
            return True
        for table in (w.gantt.table, w.tasks.table):
            if table.state() == QAbstractItemView.EditingState:
                return True
        return False

    def pull(self, force=False):
        if not self.active:
            return
        if self.busy() and not force:
            self.soon.start()                      # try again in a moment
            return
        w = self.w
        keep_nodes = w.scene.selected_node_ids()
        keep_edges = [it.edge_id for it in w.scene.selectedItems() if hasattr(it, "edge_id")]
        keep_tasks = list(w.tasks.selected)
        try:
            changed = self.session.pull()
        except OSError as err:
            w.status(f"Couldn't read the shared folder: {err}")
            return
        if changed:
            p = w.project
            w.scene.select_ids([i for i in keep_nodes if i in p.nodes],
                               edge_ids=[i for i in keep_edges if i in p.edges])
            w.tasks.selected = [i for i in keep_tasks if i in p.nodes]
            w.tasks.refresh()
            w.status("Updated with other people's changes")
        # keep watching files that appeared since
        for path in self.session._journal_paths():
            if path not in self.watcher.files():
                self.watcher.addPath(path)
        self.update_label()

    def update_label(self):
        s = self.session
        if s is None:
            self.label.hide()
            return
        here = s.here_now()
        names = ", ".join(sorted(i.get("name") or "someone" for i in here))
        self.label.setText("● Shared" + (f" · {names} here" if here else " · just you right now"))
        everyone = s.others()
        lines = [f"Shared board in {s.dir}", f"You: {s.name} (ids end in {s.slot:02d})"]
        for info in sorted(everyone.values(), key=lambda i: i.get("name", "")):
            lines.append(f"{info.get('name') or 'someone'}: "
                         + ("here now" if info in here else "away"))
        self.label.setToolTip("\n".join(lines))
        self.label.show()
