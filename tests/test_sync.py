"""Shared-folder sync: two (or three) people editing the same board.

Each "person" is a Project with its own SyncSession on the same folder, as if
OneDrive had copied the files between their computers.
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from flowboard import sync  # noqa: E402
from flowboard.model import Project  # noqa: E402


class FakeTime:
    def __init__(self):
        self.ms = 1_800_000_000_000

    def __call__(self):
        self.ms += 5
        return self.ms


def shared_board(tmp_path):
    p = Project()
    a = p.add_node("box", 0, 0, text="Weld frame")
    p.add_node("box", 300, 0, text="Paint frame")
    p.add_edge(a.id, a.id + 1)
    path = str(tmp_path / "Rig.flow")
    sync.SyncSession.share(p, path)
    return path


def person(path, actor, clock):
    p = Project()
    s = sync.SyncSession(p, path, actor=actor, name=actor, now=clock)
    s.start()
    return p, s


def test_two_people_see_each_others_edits(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    weld = next(n for n in chris.nodes.values() if n.text == "Weld frame")
    chris.update_node(weld.id, text="Weld frame (TIG)")
    cs.push()
    assert ss.pull() is True
    assert sam.nodes[weld.id].text == "Weld frame (TIG)"
    # Sam adds a task and ticks one off
    new = sam.add_node("box", 600, 0, text="Deburr")
    sam.set_done([weld.id])
    ss.push()
    cs.pull()
    assert chris.nodes[new.id].text == "Deburr"
    assert chris.nodes[weld.id].done
    assert not chris.dirty                                # nothing left unsaved
    # a third person opening later gets everything from the change files
    jo, js = person(path, "jo", clock)
    assert jo.nodes[new.id].text == "Deburr" and jo.nodes[weld.id].text == "Weld frame (TIG)"
    assert {o["name"] for o in js.others().values()} == {"chris", "sam"}


def test_different_fields_both_survive_and_same_field_newest_wins(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    nid = next(iter(chris.nodes))
    # at the same time (before either syncs): Chris renames, Sam sets priority
    chris.update_node(nid, text="Chris's name")
    sam.update_node(nid, priority="urgent")
    cs.push()
    ss.push()
    sam.update_node(nid, text="Sam's later name")          # a later rename of the same field
    ss.push()
    cs.pull()
    ss.pull()
    for p in (chris, sam):
        assert p.nodes[nid].priority == "urgent"
        assert p.nodes[nid].text == "Sam's later name"      # newest wins, for both


def test_deleting_wins_over_an_older_edit(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    nid = next(iter(chris.nodes))
    sam.update_node(nid, text="edited")                     # older
    ss.push()
    chris.delete(node_ids=[nid])                            # newer
    cs.push()
    cs.pull()
    ss.pull()
    assert nid not in chris.nodes and nid not in sam.nodes
    assert not chris.edges and not sam.edges                # its arrow went too


def test_new_ids_never_clash(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    assert cs.slot != ss.slot
    a = [chris.add_node("box", 0, 0, text=f"c{k}").id for k in range(5)]
    b = [sam.add_node("box", 0, 0, text=f"s{k}").id for k in range(5)]
    assert not set(a) & set(b)
    assert all(i % 100 == cs.slot for i in a) and all(i % 100 == ss.slot for i in b)
    cs.push()
    ss.push()
    cs.pull()
    ss.pull()
    assert {n.text for n in chris.nodes.values()} == {n.text for n in sam.nodes.values()}
    assert len(chris.nodes) == 12


def test_undo_does_not_undo_other_peoples_edits(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    ids = sorted(chris.nodes)
    chris.update_node(ids[0], text="mine")
    cs.push()
    sam.update_node(ids[1], text="Sam's")
    ss.push()
    cs.pull()
    chris.undo()                                            # undo my rename only
    assert chris.nodes[ids[0]].text == "Weld frame"
    assert chris.nodes[ids[1]].text == "Sam's"
    cs.push()
    ss.pull()
    assert sam.nodes[ids[0]].text == "Weld frame" and sam.nodes[ids[1]].text == "Sam's"


def test_half_written_and_damaged_lines_are_handled(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    nid = next(iter(chris.nodes))
    other = os.path.join(sync.sync_dir(path), "changes-sam.jsonl")
    op = {"t": "9999999999999-0000-sam", "a": "sam", "k": "nodes", "id": nid, "op": "set",
          "f": "text", "v": "from Sam"}
    line = json.dumps(op)
    with open(other, "w") as fh:
        fh.write("not json\n" + line[:20])                # OneDrive caught it half-copied
    assert cs.pull() is False
    with open(other, "a") as fh:
        fh.write(line[20:] + "\n")
    assert cs.pull() is True and chris.nodes[nid].text == "from Sam"


def test_settings_sections_sprints_labels_people_sync(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    chris.add_label("Welding")
    sec = chris.add_section("Fabrication")
    sp = chris.add_sprint("Sprint 1")
    who = chris.add_person("Jo")
    chris.set_settings(title="Camera rig")
    cs.push()
    ss.pull()
    assert sam.settings.labels[0][0] == "Welding" and sam.settings.title == "Camera rig"
    assert sam.sections[sec.id].name == "Fabrication"
    assert sam.sprints[sp.id].name == "Sprint 1" and sam.sprints[sp.id].start == sp.start
    assert sam.people[who.id].name == "Jo"


def test_clock_orders_edits():
    c = sync.Clock("a", now=lambda: 1000)
    t1, t2 = c.tick(), c.tick()
    assert t1 < t2                                          # same millisecond: the counter moves on
    c.observe("0000000005000-0003-b")
    assert c.tick() > "0000000005000-0003-b"                # never behind what it has seen


# ---------------------------------------------------------------- in the window
def test_window_shares_and_merges_another_persons_edits(tmp_path, monkeypatch):
    import pytest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from flowboard.main_window import MainWindow
    from flowboard.sync_ui import SyncController
    monkeypatch.setattr(SyncController, "busy", lambda self: False)
    w = MainWindow(restore_last=False)
    w.sync.ask_who = False
    w.qsettings.setValue("sync/actor", "chrisPC")
    t = w.project.add_node("box", 0, 0, text="Weld frame")
    path = str(tmp_path / "shared" / "Rig.flow")
    os.makedirs(os.path.dirname(path))
    w.sync.share_to(path)
    assert w.sync.active and sync.is_shared(path) and "(shared)" in w.windowTitle()
    # my edit reaches the folder
    w.project.update_node(t.id, text="Weld frame (TIG)")
    w.sync.push()
    clock = FakeTime()
    sam, ss = person(path, "sam", clock)
    assert sam.nodes[t.id].text == "Weld frame (TIG)"
    # Sam's edit arrives in my window, and my selection survives the merge
    w.scene.select_ids([t.id])
    sam.update_node(t.id, priority="urgent")
    ss.push()
    w.sync.pull()
    assert w.project.nodes[t.id].priority == "urgent"
    assert w.scene.selected_node_ids() == [t.id]
    assert "here" in w.sync.label.text()
    # "who am I" sets up My tasks
    me = w.project.add_person("Chris")
    w.sync.set_me(me.id, "Chris")
    assert w.filter_bar.mine.isVisible() is False or w.filter_bar.me == me.id
    w.project.update_node(t.id, people=[me.id])
    w.filter_bar.mine.setChecked(True)
    assert w.tasks.model.ids == [t.id]
    # Save just writes to the shared folder; the base file is left alone
    before = os.path.getmtime(path)
    w.save()
    assert os.path.getmtime(path) == before
    w.sync.stop()
    assert not w.sync.active
    w.close()


def test_personal_view_settings_do_not_sync(tmp_path):
    path = shared_board(tmp_path)
    clock = FakeTime()
    chris, cs = person(path, "chris", clock)
    sam, ss = person(path, "sam", clock)
    sec = chris.add_section("Fabrication")
    cs.push()
    ss.pull()
    chris.set_settings(gantt_day_width=5, gantt_text_scale=1.5, show_ticks=False, title="Rig")
    chris.update_section(sec.id, collapsed=True)
    cs.push()
    sam.set_settings(gantt_day_width=36)
    ss.pull()
    assert sam.settings.title == "Rig"                       # board settings do sync
    assert sam.settings.gantt_day_width == 36                # my zoom stays mine
    assert sam.settings.gantt_text_scale == 1.0 and sam.settings.show_ticks is True
    assert sam.sections[sec.id].collapsed is False
