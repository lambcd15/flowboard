"""Smoke tests for the windows, Gantt dragging and exports (run headless)."""
import os
import sys
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "examples"))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from flowboard.main_window import MainWindow
    from make_example import build
    path = str(tmp_path / "rig.flow")
    build(date(2026, 11, 30)).save(path)
    w = MainWindow(path)
    w.resize(1400, 850)
    w.show()
    app.processEvents()
    yield w
    w.project._dirty = False
    w.close()


def test_typing_in_a_new_box_is_not_stolen_by_shortcuts(window, app):
    v, s, p = window.view, window.scene, window.project
    v.setFocus()
    before = len(p.nodes)
    QTest.keyClick(v.viewport(), Qt.Key_B)
    QTest.keyClicks(v.viewport(), "Ball bearing")     # B, a, l, n... are all shortcuts
    QTest.keyClick(v.viewport(), Qt.Key_Escape)
    app.processEvents()
    app.processEvents()
    assert len(p.nodes) == before + 1
    assert any(n.text == "Ball bearing" for n in p.nodes.values())


def test_editing_in_gantt_shows_on_flowchart(window, app):
    p = window.project
    nid = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    from flowboard.gantt import C_DAYS
    row = window.gantt.model.rows.index(("t", nid))
    idx = window.gantt.model.index(row, C_DAYS)
    window.gantt.model.setData(idx, 7)
    assert p.nodes[nid].duration == 7
    app.processEvents()
    lines = window.scene.node_items[nid]._schedule_lines(p.nodes[nid], 400)
    assert "Sam" in " ".join(t for t, _ in lines)


def test_dragging_a_bar_moves_the_task(window, app):
    window.tabs.setCurrentIndex(1)
    app.processEvents()
    p, chart = window.project, window.gantt.chart
    nid = next(n.id for n in p.nodes.values() if n.text == "Build some 3D printed prototypes")
    row = chart.gp.L.rows.index(("t", nid))
    rect = chart.gp.bar_rect(row, nid)
    old = p.nodes[nid].start
    start = QPoint(int(rect.center().x()), int(rect.center().y()))
    end = start + QPoint(int(chart.gp.L.day_w * 3), 0)
    QTest.mousePress(chart, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(chart, end)
    QTest.mouseRelease(chart, Qt.LeftButton, Qt.NoModifier, end)
    assert p.nodes[nid].start > old


def test_exports(window, tmp_path):
    from flowboard import export
    for what in ("flow", "gantt"):
        opts = export.ExportOptions(what=what)
        pdf = tmp_path / f"{what}.pdf"
        assert export.export_pdf(str(pdf), opts, window.project, window.scene) == 1
        assert pdf.read_bytes().startswith(b"%PDF")
        svg = tmp_path / f"{what}.svg"
        export.export_svg(str(svg), opts, window.project, window.scene)
        assert "Research lights" in svg.read_text(encoding="utf-8")
    tiled = export.ExportOptions(what="flow", layout="tile", scale=150)
    assert export.export_pdf(str(tmp_path / "t.pdf"), tiled, window.project, window.scene) > 1
    assert not window.scene.exporting        # canvas back to normal afterwards


def test_side_plus_creates_then_links_nearby(app):
    from flowboard.canvas import FlowScene, FlowView
    from flowboard.model import Project
    p = Project()
    scene = FlowScene(p)
    view = FlowView(scene)
    a = p.add_node("box", 0, 0, "L")
    # nothing below: a new box of the same size appears below, linked
    new = scene.extend_from(a.id, "bottom")
    assert (new.w, new.h) == (a.w, a.h) and new.y > a.y + a.h
    assert any(e.src == a.id and e.dst == new.id for e in p.edges.values())
    scene.finish_text_edit()
    # a box already sits to the right: clicking + links to it instead
    b = p.add_node("box", a.w + 100, 20, "M")
    before = len(p.nodes)
    got = scene.extend_from(a.id, "right")
    assert got.id == b.id and len(p.nodes) == before
    assert any(e.src == a.id and e.dst == b.id for e in p.edges.values())
    # Shift+click forces a new box, placed so it doesn't overlap the old one
    forced = scene.extend_from(a.id, "bottom", force_new=True)
    assert forced.id != new.id and abs(forced.x - new.x) >= new.w
    # one undo removes the new box and its arrow together
    n_edges = len(p.edges)
    p.undo()
    assert forced.id not in p.nodes and len(p.edges) == n_edges - 1
    del view


def test_clicking_the_plus_button(app):
    from PySide6.QtCore import QPointF
    from flowboard.canvas import SIDE_OFF, FlowScene, FlowView
    from flowboard.model import Project
    p = Project()
    scene = FlowScene(p)
    view = FlowView(scene)
    view.resize(800, 600)
    view.show()
    a = p.add_node("box", 0, 0, "M")
    item = scene.node_items[a.id]
    item._hover = True                       # as if the mouse were over it
    target = view.mapFromScene(QPointF(a.x + a.w + SIDE_OFF, a.y + a.h / 2))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, target)
    assert len(p.nodes) == 2 and len(p.edges) == 1
    right = [n for n in p.nodes.values() if n.id != a.id][0]
    assert right.x > a.x + a.w


# ------------------------------------------------- sections and Gantt-only tasks
def test_sections_collapse_and_summary(window, app):
    p, page = window.project, window.gantt
    lights = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    order = next(n.id for n in p.nodes.values() if n.text == "Order lights")
    sec = p.add_section("Lighting", node_ids=[lights, order])
    page.refresh()
    rows = page.layout_.rows
    i = rows.index(("s", sec.id))
    assert rows[i + 1:i + 3] == [("t", lights), ("t", order)]
    start, end, count = page.layout_.section_info[sec.id]
    assert count == 2 and start == p.nodes[lights].start and end == p.end_date(order)
    p.update_section(sec.id, undoable=False, collapsed=True)
    page.refresh()
    assert ("t", lights) not in page.layout_.rows and ("s", sec.id) in page.layout_.rows
    p.delete_section(sec.id)
    assert p.nodes[lights].section is None


def test_gantt_only_task_link_and_put_on_flowchart(window, app):
    from flowboard.gantt import C_DEPS
    p, page, scene = window.project, window.gantt, window.scene
    review = next(n.id for n in p.nodes.values() if n.text == "Client review")
    t = page.add_task(start=date(2026, 12, 1))
    p.update_node(t.id, text="Write user manual", duration=3)
    assert t.id not in scene.node_items                  # not on the board
    row = page.layout_.rows.index(("t", t.id))
    page.model.setData(page.model.index(row, C_DEPS), f"{review}")   # depends on review
    assert any(e.src == review and e.dst == t.id for e in p.edges.values())
    assert p.nodes[t.id].start > p.end_date(review)      # auto-shift pushed it after
    window.place_on_flowchart([t.id])
    assert p.nodes[t.id].on_flow and t.id in scene.node_items
    assert any(e.src == review and e.dst == t.id for e in p.edges.values())
    assert len(scene.edge_items) == len(p.edges)         # the link shows on the board
    p.update_node(t.id, on_flow=False)                   # and can go back again
    assert t.id not in scene.node_items


def test_timeline_range_is_user_defined(window, app):
    p, page = window.project, window.gantt
    p.set_settings(undoable=False, gantt_start="2026-01-01", gantt_end="2028-06-30")
    page.refresh()
    L = page.layout_
    assert L.first == date(2026, 1, 1) and L.last == date(2028, 6, 30)
    p.set_settings(undoable=False, gantt_day_width=0.8)   # "Years" zoom
    page.refresh()
    window.gantt.chart.grab()                             # paints without error
    p.set_settings(undoable=False, gantt_start=None, gantt_end=None)
    page.refresh()
    assert page.layout_.first <= date(2026, 11, 30)


def test_sections_from_heading_boxes(window):
    p = window.project
    head = next(n.id for n in p.nodes.values() if n.text.startswith("Determine the required"))
    n = p.sections_from_headings([head])
    assert n >= 8
    assert not p.nodes[head].in_gantt
    sec = next(iter(p.sections.values()))
    assert sec.name.startswith("Determine")
    assert p.nodes[next(i for i in p.nodes if p.nodes[i].text == "Client review")].section == sec.id


def test_version1_files_still_open(app):
    from flowboard.model import Project
    path = os.path.join(os.path.dirname(__file__), "data", "version1_board.flow")
    if os.path.exists(path):
        p = Project()
        p.open(path)
        assert p.nodes and all(n.on_flow for n in p.nodes.values())


def test_due_dates_and_box_date_display(window, app):
    from flowboard.gantt import C_DUE
    p, page, scene = window.project, window.gantt, window.scene
    nid = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    n = p.nodes[nid]
    item = scene.node_items[nid]
    text = lambda: " ".join(t for t, _ in item._schedule_lines(p.nodes[nid], 1000))
    assert "→" in text()                                  # start and end both shown
    p.set_settings(undoable=False, box_date_style="labelled")
    assert "Start" in text() and "End" in text()
    # due date set from the Gantt table, before the task can finish -> late
    page.refresh()
    row = page.layout_.rows.index(("t", nid))
    page.model.setData(page.model.index(row, C_DUE), to_q(n.start))
    assert p.nodes[nid].deadline == n.start and nid in p.late_tasks()
    lines = item._schedule_lines(p.nodes[nid], 1000)
    assert any(late for _, late in lines) and "Due" in text()
    page.refresh()
    assert nid in page.layout_.late
    page.chart.grab()                                     # paints the flags/hatching
    # per-box hide beats the board setting, and the board can hide everything
    p.update_node(nid, show_dates="hide")
    assert "Due" not in text() and "Start" not in text()
    p.update_node(nid, show_dates="default")
    p.set_settings(undoable=False, show_schedule=False, show_people=False)
    assert item._schedule_lines(p.nodes[nid], 1000) == []
    p.update_node(nid, show_dates="show")
    assert "Start" in text()


def to_q(d):
    from PySide6.QtCore import QDate
    return QDate(d.year, d.month, d.day)


# ------------------------------------------------------------ hand-routed arrows
def _board(app):
    from flowboard.canvas import FlowScene, FlowView
    from flowboard.model import Project
    p = Project()
    scene = FlowScene(p)
    view = FlowView(scene)
    view.resize(900, 700)
    view.show()
    return p, scene, view


def test_drag_an_arrow_like_a_trace(app):
    from PySide6.QtCore import QPointF
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, "M")
    b = p.add_node("box", 400, 300, "M")
    e = p.add_edge(a.id, b.id)
    item = scene.edge_items[e.id]
    # auto route: across from a's right side, then down into b
    (x0, y0), (x1, y1) = item.pts[0], item.pts[1]
    assert y0 == y1                                      # first run is horizontal
    grab = view.mapFromScene(QPointF((x0 + x1) / 2, y0))
    drop = view.mapFromScene(QPointF((x0 + x1) / 2 + 50, y0 + 30))   # sideways part ignored
    QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, grab)
    QTest.mouseMove(view.viewport(), view.mapFromScene(QPointF((x0 + x1) / 2 + 5, y0 + 10)))
    QTest.mouseMove(view.viewport(), drop)
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, drop)
    edge = p.edges[e.id]
    assert edge.style == "manual" and edge.points
    assert item.pts[0][1] == y0 + 30 and item.pts[0][0] == x0     # slid down, still on a's side
    # moving both boxes together carries the hand-made shape with them
    before = [tuple(q) for q in edge.points]
    scene.select_ids([a.id, b.id])
    scene.nudge(100, 0)
    assert [tuple(q) for q in p.edges[e.id].points] == [(x + 100, y) for x, y in before]
    # undo puts the automatic route back
    p.undo()
    p.undo()
    assert p.edges[e.id].style == "auto"


def test_gaps_at_crossings_and_unrelated_boxes(app):
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 200, "M")          # horizontal arrow a -> b
    b = p.add_node("box", 600, 200, "M")
    c = p.add_node("box", 300, 0, "S")          # vertical arrow c -> d crossing it
    d = p.add_node("box", 300, 500, "S")
    h = p.add_edge(a.id, b.id)
    v = p.add_edge(c.id, d.id)
    scene.reroute_all()
    assert scene.edge_items[h.id].gaps and not scene.edge_items[v.id].gaps
    # a box sitting on the line the arrow can't avoid: hand-route straight through it
    blocker = p.add_node("box", 450, 200, "S")
    p.update_edge(h.id, style="manual", points=[[350, 250], [560, 250]])
    scene.reroute_all()
    r = scene.node_items[blocker.id].scene_rect()
    assert any(g.contains(r) for g in scene.edge_items[h.id].gaps)


def test_cursor_is_always_set_over_boxes(app):
    from PySide6.QtCore import QPointF
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, "M")
    view.update_cursor(view.mapFromScene(QPointF(100, 50)))
    assert view.viewport().cursor().shape() == Qt.ArrowCursor
    item = scene.node_items[a.id]
    item.setSelected(True)
    view.update_cursor(view.mapFromScene(QPointF(a.w, a.h)))     # resize corner
    assert view.viewport().cursor().shape() == Qt.SizeFDiagCursor


def test_shuffle_gantt_rows(window, app):
    p, page = window.project, window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    tasks = page.layout_.task_rows()
    first, second, last = tasks[0], tasks[1], tasks[-1]
    # drop the last row in front of the first (table drag and drop)
    page.move_rows([page.layout_.rows.index(("t", last))], 0)
    page.refresh()
    assert page.layout_.task_rows()[0] == last
    # Alt+Down moves the selected row down one
    page._select_rows({last})
    QTest.keyClick(page.table, Qt.Key_Down, Qt.AltModifier)
    page.refresh()
    assert page.layout_.task_rows()[:2] == [first, last]
    # dragging a bar straight down in the chart moves the row
    chart = page.chart
    r = page.layout_.rows.index(("t", first))
    rect = chart.gp.bar_rect(r, first)
    start = QPoint(int(rect.center().x()), int(rect.center().y()))
    end = QPoint(start.x(), start.y() + 30 * 3)          # three rows down
    QTest.mousePress(chart, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(chart, QPoint(start.x(), start.y() + 30))
    QTest.mouseMove(chart, end)
    old_start = p.nodes[first].start
    QTest.mouseRelease(chart, Qt.LeftButton, Qt.NoModifier, end)
    page.refresh()
    assert page.layout_.task_rows().index(first) == 3          # landed three rows lower
    assert p.nodes[first].start == old_start             # dates untouched
    # one-click back to automatic order
    p.reset_row_order()
    page.refresh()
    assert page.layout_.task_rows() == tasks


# -------------------------------------------------------------- selection
def test_shift_click_and_filtered_drag_selection(app):
    from PySide6.QtCore import QPointF
    p, scene, view = _board(app)
    view.filter_bar.hide()
    a = p.add_node("box", 0, 0, "S", color="#DBEAFE")
    b = p.add_node("box", 200, 0, "S")
    n = p.add_node("note", 400, 0)
    e = p.add_edge(a.id, b.id)
    centre = lambda nd: view.mapFromScene(QPointF(nd.x + nd.w / 2, nd.y + nd.h / 2))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, centre(a))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.ShiftModifier, centre(b))
    assert set(scene.selected_node_ids()) == {a.id, b.id}
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.ShiftModifier, centre(b))   # toggles off
    assert scene.selected_node_ids() == [a.id]

    def drag(mods=Qt.NoModifier):
        start = view.mapFromScene(QPointF(-40, -40))
        end = view.mapFromScene(QPointF(700, 300))
        QTest.mousePress(view.viewport(), Qt.LeftButton, mods, start)
        QTest.mouseMove(view.viewport(), view.mapFromScene(QPointF(10, 10)))
        QTest.mouseMove(view.viewport(), end)
        QTest.mouseRelease(view.viewport(), Qt.LeftButton, mods, end)

    drag()
    assert set(scene.selected_node_ids()) == {a.id, b.id, n.id} and scene.selected_edge_ids() == [e.id]
    view.filter.arrows = view.filter.notes = False                # boxes only
    drag()
    assert set(scene.selected_node_ids()) == {a.id, b.id} and not scene.selected_edge_ids()
    view.filter.color = "#DBEAFE"                                 # only blue boxes
    drag()
    assert scene.selected_node_ids() == [a.id]
    view.filter = type(view.filter)()                             # back to everything
    view.filter.notes = True
    scene.select_ids([a.id])
    view.filter.boxes = view.filter.arrows = False
    drag(Qt.ShiftModifier)                                        # Shift+drag adds the note
    assert set(scene.selected_node_ids()) == {a.id, n.id}
    view.filter = type(view.filter)()
    drag(Qt.AltModifier)                                          # Alt+drag removes everything
    assert not scene.selectedItems()


def test_narrow_and_select_similar(app):
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, "S", color="#DBEAFE")
    b = p.add_node("box", 200, 0, "S", color="#DBEAFE")
    c = p.add_node("box", 400, 0, "S")
    p.add_edge(a.id, c.id)
    scene.select_where(lambda it: scene.item_color(it) == "#DBEAFE")
    assert set(scene.selected_node_ids()) == {a.id, b.id}
    scene.select_ids([a.id, b.id, c.id])
    scene.select_where(lambda it: it is scene.node_items[c.id], "narrow")
    assert scene.selected_node_ids() == [c.id]
    scene.select_linked(a.id)
    assert set(scene.selected_node_ids()) == {a.id, c.id} and len(scene.selected_edge_ids()) == 1
    scene.invert_selection()
    assert scene.selected_node_ids() == [b.id]


def test_gantt_shift_click_bars_multi_selects(window, app):
    page = window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    t = page.layout_.task_rows()
    page.select_node(t[0])
    page.select_node(t[2], additive=True)
    page.select_node(t[3], additive=True)
    assert page.selected_task_ids() == [t[0], t[2], t[3]]
    page.select_node(t[2], additive=True)                         # toggles off
    assert page.selected_task_ids() == [t[0], t[3]]


def test_gantt_text_size_for_presenting(window, app, tmp_path):
    from flowboard import export, gantt
    page = window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    h1, row1 = page.chart.height(), page.table.rowHeight(0)
    pt1 = page.table.font().pointSizeF()
    page.text_step(1)
    page.text_step(1)
    page.set_text_size(2.0)
    page.refresh()
    assert window.project.settings.gantt_text_scale == 2.0
    assert page.table.rowHeight(0) == 2 * row1 and page.chart.height() > 1.8 * h1
    assert abs(page.table.font().pointSizeF() - 2 * pt1) < 0.01
    page.chart.grab()
    # the scaled view still lines up for clicking: row under a bar's centre is that bar's row
    L = page.layout_
    nid = L.task_rows()[2]
    rect = page.chart.gp.bar_rect(L.rows.index(("t", nid)), nid)
    if rect:
        assert page.chart._hit(rect.center())[2] == nid
    assert export.export_pdf(str(tmp_path / "big.pdf"), export.ExportOptions(what="gantt"),
                             window.project, window.scene) == 1
    page.set_text_size(1.0)
    page.refresh()
    assert gantt.ROW_H == 30 and page.table.rowHeight(0) == row1


def test_open_recent(window, tmp_path):
    w = window
    w._clear_recent()
    paths = []
    for name in ("one", "two", "three"):
        path = str(tmp_path / f"{name}.flow")
        w.project.save(path)
        w._open_path(path)
        paths.append(os.path.abspath(path))
    assert w.recent_files() == paths[::-1]                    # newest first
    w._open_path(paths[0])                                     # re-opening moves it to the top
    assert w.recent_files()[0] == paths[0] and len(w.recent_files()) == 3
    os.remove(paths[1])
    w._fill_recent()
    texts = [a.text() for a in w.recent_menu.actions()]
    assert any("missing" in t for t in texts) and "Remove missing boards" in texts
    w._prune_recent()
    assert paths[1] not in w.recent_files()
    w._clear_recent()
    assert w.recent_files() == []


def test_drag_bar_into_predecessor_flags_overlap(window, app):
    p, page = window.project, window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    a = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    b = next(n.id for n in p.nodes.values() if n.text == "Order lights")
    chart = page.chart
    r = page.layout_.rows.index(("t", b))
    rect = chart.gp.bar_rect(r, b)
    start = QPoint(int(rect.left() + 8), int(rect.center().y()))
    end = start - QPoint(int(chart.gp.L.day_w * 2), 0)         # two days earlier
    QTest.mousePress(chart, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(chart, start - QPoint(6, 0))
    QTest.mouseMove(chart, end)
    QTest.mouseRelease(chart, Qt.LeftButton, Qt.NoModifier, end)
    page.refresh()
    assert (a, b) in page.layout_.conflicts                     # flagged, not pushed back
    assert p.overlaps()[(a, b)] >= 1
    chart.grab()                                                # paints the purple hatch
    lines = window.scene.node_items[b]._schedule_lines(p.nodes[b], 1000)
    assert any(flag == "overlap" for _, flag in lines)
    # make the link parallel: still in the flow, no flag
    p.set_link_kind(a, b, "par")
    page.refresh()
    assert not page.layout_.conflicts and (a, b) in page.layout_.parallel
    window.scene.reroute_all()
    edge = next(e for e in p.edges.values() if e.src == a and e.dst == b)
    window.scene.edge_items[edge.id].update()
    window.view.grab()                                          # paints the ∥ mark
    # back to sequential, then remove the overlap: b starts after a again
    p.set_link_kind(a, b, "seq")
    page._remove_overlap([b])
    assert p.overlaps() == {} and p.nodes[b].start > p.end_date(a)


def test_zoom_buttons_step_five_percent(window, app):
    v = window.view
    v.set_zoom(1.0)
    window.zoom_plus.click()
    assert round(v.zoom() * 100) == 105
    window.zoom_minus.click()
    window.zoom_minus.click()
    assert round(v.zoom() * 100) == 95
    v.set_zoom(0.87)                       # odd value from Ctrl+wheel snaps to the 5% grid
    v.zoom_in()
    assert round(v.zoom() * 100) == 90
    v.set_zoom(0.87)
    v.zoom_out()
    assert round(v.zoom() * 100) == 85
    page = window.gantt
    page.set_text_size(1.0)
    page.text_step(1)
    page.refresh()
    assert window.project.settings.gantt_text_scale == 1.05
    assert page.text_size.currentText() == "105%"
    page.text_step(-1)
    page.text_step(-1)
    assert window.project.settings.gantt_text_scale == 0.95
    page.set_text_size(1.0)


def test_gantt_export_has_full_width_table_columns(window, tmp_path):
    from flowboard import export
    p = window.project
    long_name = "Design mounts that can be adjusted for the full range of mandrels used on site"
    nid = next(n.id for n in p.nodes.values() if n.text.startswith("Design mounts"))
    p.update_node(nid, text=long_name)
    sam = next(pp for pp in p.people.values() if pp.name.startswith("Sam"))
    p.update_person(sam.id, name="Samantha Example-Engineer (mechanical design)")
    opts = export.ExportOptions(what="gantt")
    svg = tmp_path / "g.svg"
    export.export_svg(str(svg), opts, p, window.scene)
    text = svg.read_text(encoding="utf-8")
    assert long_name in text                                   # not cut short with "…"
    assert "Samantha Example-Engineer (mechanical design)" in text
    for title in ("ID", "Task", "People", "Start", "Days", "End", "Done", "Depends on"):
        assert f">{title}<" in text
    assert "…" not in text
    pdf = tmp_path / "g.pdf"
    assert export.export_pdf(str(pdf), opts, p, window.scene) == 1


def test_export_highlighted_only(window, tmp_path):
    from flowboard import export
    p, S = window.project, window.scene
    nid = next(n.id for n in p.nodes.values() if n.text == "Build some 3D printed prototypes")
    S.highlight_connections(nid, direct=True)
    keep, _ = S.highlighted_ids()
    focus = export.focus_items(S)
    assert focus[2] == "highlighted"
    only = focus[:2]
    try:
        full = export.flow_source(S).rect
        part = export.flow_source(S, only).rect
        assert part.width() * part.height() < full.width() * full.height()   # cropped
        for i in keep:
            assert part.contains(S.node_items[i].sceneBoundingRect())
        g_full = export.gantt_source(p, S.highlight).rect
        g_part = export.gantt_source(p, S.highlight, only).rect
        assert g_part.height() < g_full.height() and g_part.width() <= g_full.width()
        for what in ("flow", "gantt"):
            opts = export.ExportOptions(what=what, only=only)
            svg = tmp_path / f"{what}-hl.svg"
            export.export_svg(str(svg), opts, p, S)
            assert svg.read_text(encoding="utf-8").startswith("<?xml")
            assert export.export_pdf(str(tmp_path / f"{what}-hl.pdf"), opts, p, S) == 1
        assert all(it.isVisible() for it in S.all_items())   # board back to normal
        assert S.highlight is not None
    finally:
        S.clear_highlight()


def test_export_selected_only(window, tmp_path):
    from flowboard import export
    p, S = window.project, window.scene
    S.clear_highlight()
    assert export.focus_items(S) is None                     # nothing chosen: option greyed out
    boxes = [n.id for n in p.nodes.values() if n.kind == "box" and n.id in S.node_items][:2]
    S.select_ids(boxes, [])
    try:
        nodes, edges, how = export.focus_items(S)
        assert how == "selected" and set(boxes) <= nodes
        for e in edges:                                        # only arrows between chosen boxes
            assert p.edges[e].src in nodes and p.edges[e].dst in nodes
        opts = export.ExportOptions(what="flow", only=(nodes, edges))
        export.export_svg(str(tmp_path / "sel.svg"), opts, p, S)
        assert sorted(S.selected_node_ids()) == sorted(boxes)  # selection kept after export
        assert all(it.isVisible() for it in S.all_items())
    finally:
        S.clearSelection()


# ---------------------------------------------------------- multiple windows
def test_multiple_windows(app, tmp_path):
    from flowboard import main_window as mw
    from flowboard.model import Project
    paths = []
    for name in ("alpha", "beta"):
        p = Project()
        p.add_node(text=name)
        path = str(tmp_path / f"{name}.flow")
        p.save(path)
        paths.append(path)
    first = mw.open_window(paths[0])
    second = first.open_in_new_window(paths[1])
    assert second is not first and len({id(w) for w in mw.WINDOWS}) >= 2
    assert {n.text for n in second.project.nodes.values()} == {"beta"}
    assert {n.text for n in first.project.nodes.values()} == {"alpha"}   # boards stay separate
    # opening a board that's already open just switches to its window
    assert first.open_in_new_window(paths[1]) is second
    assert first.open_here(paths[1]) is second
    # the Window menu lists both
    first._fill_window_menu()
    names = [a.text() for a in first.window_menu.actions()]
    assert any("alpha.flow" in t for t in names) and any("beta.flow" in t for t in names)
    # quitting remembers both boards, and start-up brings them back
    for w in list(mw.WINDOWS):
        if w not in (first, second):
            w.project._dirty = False
    assert mw.quit_all()
    assert not mw.WINDOWS
    saved = QSettingsList()
    assert set(map(os.path.abspath, saved)) >= {os.path.abspath(p) for p in paths}
    again = mw.start_windows()
    assert {os.path.basename(w.project.path) for w in again} >= {"alpha.flow", "beta.flow"}
    for w in again:
        w.close()


def QSettingsList():
    from PySide6.QtCore import QSettings
    v = QSettings("Flowboard", "Flowboard").value("session_files", [])
    return [v] if isinstance(v, str) else list(v or [])


# ------------------------------------------------------ connection highlight
def test_highlight_connections_up_and_down(app):
    p, scene, view = _board(app)
    a, b, c, d, x = (p.add_node("box", i * 250, 0, "S", text=t) for i, t in enumerate("abcdx"))
    ab, bc, cd = p.add_edge(a.id, b.id), p.add_edge(b.id, c.id), p.add_edge(c.id, d.id)
    scene.highlight_connections(b.id)
    role = lambda n: scene.highlight_role("n", n.id)
    assert role(b) == "origin" and role(a) == "up" and role(c) == "down" and role(d) == "down"
    assert role(x) is None                                     # unrelated box is faded
    assert scene.highlight_role("e", ab.id) == "up" and scene.highlight_role("e", cd.id) == "down"
    assert view.hl_legend.isVisibleTo(view)
    scene.highlight_connections(b.id, direct=True)             # one arrow away only
    assert role(c) == "down" and role(d) is None
    scene.highlight_connections(b.id, up=False)                # downstream only
    assert role(a) is None and role(d) == "down"
    view.grab()                                                # paints halos and faded items
    scene.select_ids(*scene.highlighted_ids())
    assert set(scene.selected_node_ids()) == {b.id, c.id, d.id}
    view.setFocus()
    QTest.keyClick(view.viewport(), Qt.Key_Escape)
    assert scene.highlight is None and not view.hl_legend.isVisibleTo(view)


def test_highlight_loop_marks_both(app):
    p, scene, view = _board(app)
    a, b = p.add_node("box", 0, 0, "S"), p.add_node("box", 300, 0, "S")
    c = p.add_node("box", 600, 0, "S")
    p.add_edge(a.id, b.id)
    p.add_edge(b.id, c.id)
    p.add_edge(c.id, b.id, dependency=False)                   # a feedback loop
    scene.highlight_connections(a.id)
    assert scene.highlight_role("n", b.id) == "down"
    scene.highlight_connections(b.id)
    assert scene.highlight_role("n", c.id) == "down"           # loop arrow ignored by default
    scene.highlight_connections(b.id, loops=True)
    assert scene.highlight_role("n", c.id) == "both"           # ...unless asked: up and downstream


# ------------------------------------------------------- deleting Gantt links
def test_click_a_gantt_link_and_delete_it(window, app):
    p, page = window.project, window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    chart = page.chart
    chart.grab()                                              # paint once to record the link lines
    src = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    dst = next(n.id for n in p.nodes.values() if n.text == "Order lights")
    path = next(path for s, d, path in chart.gp.link_paths if (s, d) == (src, dst))
    # find a point on the line that isn't on top of a bar
    spot = None
    for k in range(1, 20):
        q = path.pointAtPercent(k / 20)
        if chart._hit(q)[3] is None and chart.gp.link_at(q) == (src, dst):
            spot = q.toPoint()
            break
    assert spot is not None
    QTest.mouseClick(chart, Qt.LeftButton, Qt.NoModifier, spot)
    assert chart.selected_link == (src, dst)
    QTest.keyClick(chart, Qt.Key_Delete)
    assert not any(e.src == src and e.dst == dst for e in p.edges.values())
    assert (src, dst) not in p.dependencies()
    p.undo()
    assert any(e.src == src and e.dst == dst for e in p.edges.values())


def test_delete_link_that_runs_through_a_note(app):
    from flowboard.model import Project
    p = Project()
    a, b = p.add_node(text="a"), p.add_node(text="b")
    note = p.add_node("note", text="decision")
    p.add_edge(a.id, note.id)
    p.add_edge(note.id, b.id)
    assert (a.id, b.id) in p.dependencies()
    assert p.delete_link(a.id, b.id) == 1
    assert (a.id, b.id) not in p.dependencies()
    assert any(e.src == a.id and e.dst == note.id for e in p.edges.values())   # a → note kept


# ------------------------------------------- Gantt box-select, group move, highlight
def test_shift_drag_box_selects_and_group_moves(window, app):
    p, page = window.project, window.gantt
    window.tabs.setCurrentIndex(1)
    page.refresh()
    chart = page.chart
    L = page.layout_
    tasks = [nid for nid in L.task_rows() if p.nodes[nid].start][:3]
    rects = [chart.gp.bar_rect(L.rows.index(("t", t)), t) for t in tasks]
    # box from left of the first bar's row down to the third bar's row
    x0 = int(min(r.left() for r in rects)) - 4
    start = QPoint(x0, int(rects[0].center().y()))
    end = QPoint(int(max(r.right() for r in rects)), int(rects[2].center().y()))
    if chart._hit(QPointF(start))[3] is not None:         # make sure we start off a bar
        start = QPoint(2, start.y())
    QTest.mousePress(chart, Qt.LeftButton, Qt.ShiftModifier, start)
    QTest.mouseMove(chart, start + QPoint(10, 10))
    QTest.mouseMove(chart, end)
    QTest.mouseRelease(chart, Qt.LeftButton, Qt.ShiftModifier, end)
    picked = set(page.selected_task_ids())
    assert set(tasks) <= picked
    # drag one of them sideways: all selected tasks move by the same days
    before = {t: p.nodes[t].start for t in picked if p.nodes[t].start}
    t = tasks[1]
    r = chart.gp.bar_rect(page.layout_.rows.index(("t", t)), t)
    grab = QPoint(int(r.center().x()), int(r.center().y()))
    drop = grab + QPoint(int(chart.gp.L.day_w * 7), 0)        # a week later
    QTest.mousePress(chart, Qt.LeftButton, Qt.NoModifier, grab)
    QTest.mouseMove(chart, grab + QPoint(6, 0))
    QTest.mouseMove(chart, drop)
    QTest.mouseRelease(chart, Qt.LeftButton, Qt.NoModifier, drop)
    for tid, old in before.items():
        assert p.nodes[tid].start >= old + timedelta(days=7), tid
    p.undo()                                                    # one undo puts them all back
    assert all(p.nodes[tid].start == old for tid, old in before.items())


def test_highlight_shared_between_pages(window, app):
    p, page, scene = window.project, window.gantt, window.scene
    lenses = next(n.id for n in p.nodes.values() if n.text == "Research camera lenses")
    order = next(n.id for n in p.nodes.values() if n.text == "Order camera and lenses")
    brief = next(n.id for n in p.nodes.values() if n.text.startswith("Client brief"))
    lights = next(n.id for n in p.nodes.values() if n.text == "Research lights")
    # started from the Gantt's right-click menu
    page.highlight_requested.emit(lenses, True, True, False, False)
    assert scene.highlight and scene.highlight["origin"] == lenses    # flowchart has it too
    assert page.chart.highlight is scene.highlight and page.hl_key.isVisibleTo(page)
    page.refresh()
    row = lambda nid: page.layout_.rows.index(("t", nid))
    bg = lambda nid: page.model.data(page.model.index(row(nid), 1), Qt.BackgroundRole)
    assert bg(order) is not None and bg(brief) is not None            # downstream / upstream tinted
    fg = page.model.data(page.model.index(row(lights), 1), Qt.ForegroundRole)
    assert fg is not None and fg.name().upper() == "#B6BCC6"           # unrelated row faded
    page.chart.grab()
    # cleared from the Gantt with Esc: gone on both pages
    page.chart.setFocus()
    QTest.keyClick(page.chart, Qt.Key_Escape)
    assert scene.highlight is None and page.chart.highlight is None
    assert not page.hl_key.isVisibleTo(page)


# -------------------------------------------------- boundaries and line styles
def test_boundary_around_selection_moves_its_contents(app):
    from PySide6.QtCore import QPointF
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, "S", text="a")
    b = p.add_node("box", 200, 100, "S", text="b")
    out = p.add_node("box", 900, 0, "S", text="outside")
    p.add_edge(a.id, b.id)
    scene.select_ids([a.id, b.id])
    f = scene.add_frame()
    scene.finish_text_edit()
    fr = p.nodes[f.id]
    assert fr.kind == "frame" and not fr.is_task
    assert set(scene.frame_contents(f.id)) == {a.id, b.id}
    assert p.add_edge(f.id, a.id) is None                   # boundaries don't take arrows
    # drag the boundary by its title strip: contents come along, others stay
    item = scene.node_items[f.id]
    grab = view.mapFromScene(QPointF(fr.x + 40, fr.y + 15))
    drop = view.mapFromScene(QPointF(fr.x + 40 + 100, fr.y + 15 + 50))
    QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, grab)
    QTest.mouseMove(view.viewport(), grab + QPoint(5, 5))
    QTest.mouseMove(view.viewport(), drop)
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, drop)
    assert (p.nodes[a.id].x, p.nodes[a.id].y) == (100, 50)
    assert (p.nodes[b.id].x, p.nodes[b.id].y) == (300, 150)
    assert (p.nodes[out.id].x, p.nodes[out.id].y) == (900, 0)
    p.undo()                                                  # one undo for the whole move
    assert (p.nodes[a.id].x, p.nodes[a.id].y) == (0, 0)
    # inside the boundary the mouse goes through to the board / boxes
    inside = QPointF(fr.x + fr.w / 2, fr.y + fr.h - 20)
    assert scene.node_item_at(inside) is None or scene.node_item_at(inside).node_id != f.id
    # Gantt section from the boundary
    scene.section_from_frame(f.id)
    sec = next(iter(p.sections.values()))
    assert {n.id for n in p.nodes.values() if n.section == sec.id} == {a.id, b.id}
    view.grab()


def test_arrow_line_styles_and_saving(app, tmp_path):
    from flowboard.canvas import PEN_STYLES
    from flowboard.model import Project
    p, scene, view = _board(app)
    a, b = p.add_node("box", 0, 0, "S"), p.add_node("box", 300, 0, "S")
    e = p.add_edge(a.id, b.id)
    for style in ("dashed", "dotted", "solid", "auto"):
        p.update_edge(e.id, line=style)
        view.grab()
    p.update_edge(e.id, line="dashed")
    f = p.add_node("frame", -50, -60, w=500, h=200, text="Area", line="dotted")
    path = str(tmp_path / "s.flow")
    p.save(path)
    q = Project()
    q.open(path)
    assert q.edges[e.id].line == "dashed" and q.nodes[f.id].line == "dotted"
    assert q.nodes[f.id].kind == "frame" and "dashed" in PEN_STYLES


def test_starting_a_new_text_edit_closes_the_previous_one(app):
    p, scene, view = _board(app)
    a, b = p.add_node("box", 0, 0, "S"), p.add_node("box", 300, 0, "S")
    scene.start_text_edit(scene.node_items[a.id])
    scene.start_text_edit(scene.node_items[b.id])
    assert not scene.node_items[a.id].editing          # first editor really closed
    scene.finish_text_edit(force=True)
    assert not scene.node_items[b.id].editing


def test_reshape_a_boundary_by_dragging_and_splitting_edges(app):
    """Boundary outlines are reshaped like arrows: split an edge, slide an edge,
    move a corner.  Edges stay straight, it saves, and undo puts it back."""
    import os, tempfile
    from PySide6.QtCore import QPointF
    from flowboard import storage
    from flowboard.model import Project
    p, scene, view = _board(app)
    inner = p.add_node("box", 60, 100, "S", text="inside")
    right = p.add_node("box", 330, 220, "S", text="bottom right")
    f = p.add_node("frame", 0, 0, w=480, h=320, text="Area")
    item = scene.node_items[f.id]
    scene.select_ids([f.id])
    app.processEvents()
    assert not item.custom() and len(item.corners()) == 4

    def drag(a, b):
        va, vb = view.mapFromScene(a), view.mapFromScene(b)
        QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, va)
        QTest.mouseMove(view.viewport(), va + QPoint(3, 3))
        QTest.mouseMove(view.viewport(), vb)
        QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier, vb)
        app.processEvents()

    # drag the right edge's middle dot left: splits it into two edges with a new corner
    drag(QPointF(480, 160), QPointF(300, 160))
    fr = p.nodes[f.id]
    assert len(fr.outline) == 5 and [300.0, 160.0] in fr.outline
    # undo goes back to the plain rectangle
    p.undo()
    item = scene.node_items[f.id]                  # undo rebuilds the board items
    assert p.nodes[f.id].outline == [] and not item.custom()
    # cut the bottom-right corner out (an L shape): split bottom and right edges,
    # then drag the new corners in
    item.commit_outline([QPointF(0, 0), QPointF(480, 0), QPointF(480, 160), QPointF(300, 160),
                         QPointF(300, 320), QPointF(0, 320)])
    fr = p.nodes[f.id]
    assert len(fr.outline) == 6 and (fr.w, fr.h) == (480, 320)
    members = set(scene.frame_contents(f.id))
    assert inner.id in members and right.id not in members       # the cut-out isn't inside
    # slide the lower right-hand edge (x=300) out to x=400: stays vertical
    scene.select_ids([f.id])
    drag(QPointF(300, 250), QPointF(400, 250))
    xs = sorted({c[0] for c in p.nodes[f.id].outline})
    assert xs == [0, 400, 480]
    # dragging the title still moves the boundary with what's inside it
    drag(QPointF(100, 15), QPointF(140, 55))
    assert (p.nodes[f.id].x, p.nodes[f.id].y) == (40, 40)
    assert (p.nodes[inner.id].x, p.nodes[inner.id].y) == (100, 140)
    # saved and loaded intact
    path = os.path.join(tempfile.mkdtemp(), "shape.flow")
    p.save(path)
    q = Project()
    q.open(path)
    assert q.nodes[f.id].outline == p.nodes[f.id].outline
    # double-click a corner removes it; reset goes back to a rectangle
    n_before = len(p.nodes[f.id].outline)
    corner = QPointF(p.nodes[f.id].x + 480, p.nodes[f.id].y + 160)
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, view.mapFromScene(corner))
    app.processEvents()
    assert len(p.nodes[f.id].outline) in (0, n_before - 1)
    scene.reset_frame_outline(f.id)
    assert p.nodes[f.id].outline == []


def test_boundary_corners_are_rounded_like_arrow_bends(app):
    from PySide6.QtCore import QPointF
    p, scene, view = _board(app)
    f = p.add_node("frame", 0, 0, w=400, h=300, text="Area")
    item = scene.node_items[f.id]
    for shape in (None, [QPointF(0, 0), QPointF(400, 0), QPointF(400, 150), QPointF(200, 150),
                         QPointF(200, 300), QPointF(0, 300)]):
        if shape:
            item.commit_outline(shape)
        path = item.outline_path()
        assert not path.contains(QPointF(1, 1))        # the sharp corner is cut off
        assert path.contains(QPointF(20, 20))
    assert path.contains(QPointF(201, 151))            # the inside (notch) corner is rounded too
    assert not path.contains(QPointF(230, 180))        # but the notch is still cut out


def test_stacking_defaults_and_front_back_for_everything(app):
    """Boxes, arrows and boundaries share one stacking order."""
    import os, tempfile
    from flowboard.model import Project
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, text="a")
    b = p.add_node("box", 300, 0, text="b")
    e = p.add_edge(a.id, b.id)
    outer = p.add_node("frame", -40, -60, w=600, h=300, text="outer")
    inner = p.add_node("frame", -20, -40, w=250, h=200, text="inner")
    # defaults: boundaries at the back (nested one in front of its parent), arrows under boxes
    assert p.nodes[outer.id].z < p.nodes[inner.id].z < p.edges[e.id].z < min(a.z, b.z)
    c = p.add_node("box", 600, 0, text="c")
    e2 = p.add_edge(b.id, c.id)
    assert p.edges[e2.id].z == p.edges[e.id].z               # arrows start level
    # an arrow to the front, a boundary to the front, a box to the back
    scene.select_ids(edge_ids=[e.id])
    scene.arrange("front")
    assert p.edges[e.id].z > max(n.z for n in p.nodes.values())
    assert scene.edge_items[e.id].zValue() == p.edges[e.id].z
    scene.select_ids([outer.id])
    scene.arrange("front")
    assert scene.node_items[outer.id].zValue() == max(scene.node_items[i].zValue() for i in p.nodes)
    scene.select_ids([a.id])
    scene.arrange("back")
    assert p.nodes[a.id].z == min(p._all_z())
    # renumbered tidily, ties kept
    assert sorted(set(p._all_z())) == [float(i) for i in range(1, len(set(p._all_z())) + 1)]
    # one undo step each
    p.undo()
    assert p.nodes[a.id].z != min(p._all_z())
    # saved and loaded
    path = os.path.join(tempfile.mkdtemp(), "z.flow")
    p.save(path)
    q = Project()
    q.open(path)
    assert q.edges[e.id].z == p.edges[e.id].z and q.nodes[outer.id].z == p.nodes[outer.id].z


def test_forward_backward_only_steps_past_overlapping_things(app):
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, text="a")
    b = p.add_node("box", 60, 30, text="b overlaps a")
    far = p.add_node("box", 900, 900, text="far away")
    assert a.z < b.z < far.z
    scene.select_ids([a.id])
    scene.arrange("forward")                     # past b (overlapping), not past far
    assert p.nodes[b.id].z < p.nodes[a.id].z < p.nodes[far.id].z
    scene.arrange("forward")                     # nothing else overlaps: no change
    assert p.nodes[a.id].z < p.nodes[far.id].z
    scene.arrange("backward")
    assert p.nodes[a.id].z < p.nodes[b.id].z


def test_arrow_in_front_of_a_box_runs_across_it(app):
    from PySide6.QtCore import QRectF
    p, scene, view = _board(app)
    a = p.add_node("box", 0, 0, text="a")
    b = p.add_node("box", 600, 0, text="b")
    mid = p.add_node("box", 300, 0, text="in the way")
    e = p.add_edge(a.id, b.id, style="manual", points=[])
    it = scene.edge_items[e.id]
    it.pts = [(160, 40), (600, 40)]                # straight through the middle box
    it._bounds = QRectF(160, 30, 440, 20)
    scene.compute_gaps()
    assert it.gaps                                 # behind the box: broken around it
    scene.select_ids(edge_ids=[e.id])
    scene.arrange("front")
    it.pts = [(160, 40), (600, 40)]
    it._bounds = QRectF(160, 30, 440, 20)
    scene.compute_gaps()
    assert not it.gaps                             # in front: runs straight across


def test_old_files_keep_their_look_when_stacking_is_added(app):
    from flowboard.model import Project
    p = Project()
    data = {"next_id": 10, "settings": {}, "people": [], "sections": [], "layered": False,
            "nodes": [dict(id=1, kind="box", x=0, y=0, w=160, h=80, z=5),
                      dict(id=2, kind="box", x=300, y=0, w=160, h=80, z=2),
                      dict(id=3, kind="frame", x=-20, y=-40, w=200, h=150, z=9),
                      dict(id=4, kind="frame", x=-50, y=-60, w=700, h=300, z=7)],
            "edges": [dict(id=5, src=1, dst=2), dict(id=6, src=2, dst=1)]}
    p._load_dict(data)
    z = {k: v.z for k, v in p.nodes.items()}
    assert z[4] < z[3] < p.edges[5].z == p.edges[6].z < z[2] < z[1]


def test_alt_click_lists_overlapping_things_to_pick_from(app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QMenu
    p, scene, view = _board(app)
    f = p.add_node("frame", 0, 0, w=500, h=300, text="Area")
    a = p.add_node("box", 100, 100, text="bottom box")
    b = p.add_node("box", 140, 120, text="top box")
    app.processEvents()
    under = scene.items_under(QPointF(170, 150))
    assert [scene.describe(i) for i in under] == ["Box: top box", "Box: bottom box", "Boundary: Area"]
    # pick the hidden one from the list
    m = QMenu()
    acts = view.fill_pick_menu(m, under)
    pick = next(a_ for a_, it in acts.items() if it.node_id == a.id)
    m.hovered.emit(pick)
    assert scene._peek is not None                 # outlined while hovering
    m.triggered.emit(pick)
    m.aboutToHide.emit()
    assert scene._peek is None
    assert scene.selected_node_ids() == [a.id]
    # just inside a boundary (no box there) the boundary is still listed
    assert [scene.describe(i) for i in scene.items_under(QPointF(400, 250))] == ["Boundary: Area"]


def test_highlight_whats_inside_a_boundary(app):
    from flowboard.canvas import FrameItem
    p, scene, view = _board(app)
    feed = p.add_node("box", -400, 100, text="feeds in")
    a = p.add_node("box", 40, 60, text="a")
    b = p.add_node("box", 40, 220, text="b")
    out = p.add_node("box", 500, 220, text="leads to")
    other = p.add_node("box", 500, 600, text="unrelated")
    f = p.add_node("frame", 0, 0, w=300, h=400, text="Area")
    e_in = p.add_edge(feed.id, a.id)
    e_ab = p.add_edge(a.id, b.id)
    e_out = p.add_edge(b.id, out.id)
    scene.highlight_frame(f.id)
    role = scene.highlight_role
    assert role("n", f.id) == "origin"
    assert role("n", a.id) == role("n", b.id) == "inside" and role("e", e_ab.id) == "inside"
    assert role("n", feed.id) == "up" and role("e", e_in.id) == "up"
    assert role("n", out.id) == "down" and role("e", e_out.id) == "down"
    assert role("n", other.id) is None                       # dimmed
    nodes, edges = scene.highlighted_ids()
    assert {a.id, b.id, f.id, feed.id, out.id} == nodes
    scene.highlight_frame(f.id, links=False)
    assert role("n", feed.id) is None and role("n", a.id) == "inside"
    view.grab()                                              # paints without errors


def test_escape_clears_highlight_then_selection_from_anywhere(app):
    from flowboard.main_window import MainWindow
    w = MainWindow()
    p, S = w.project, w.scene
    a = p.add_node("box", 0, 0, text="a")
    b = p.add_node("box", 300, 0, text="b")
    p.add_edge(a.id, b.id)
    S.select_ids([a.id, b.id])
    S.highlight_connections(a.id)
    w.escape()
    assert S.highlight is None and S.selected_node_ids()      # first Esc: highlight
    w.escape()
    assert not S.selected_node_ids()                          # second Esc: selection
    w.close()


def test_boundary_title_can_sit_left_centre_or_right(app):
    import os, tempfile
    from flowboard.model import Project
    p, scene, view = _board(app)
    f = p.add_node("frame", 0, 0, w=500, h=300, text="Area")
    assert p.nodes[f.id].align == "left"
    for key in ("center", "right"):
        p.update_node(f.id, align=key)
        view.grab()                                     # paints
    scene.start_text_edit(scene.node_items[f.id])       # editor follows the alignment
    assert scene._editor.document().defaultTextOption().alignment() == Qt.AlignRight
    scene.finish_text_edit(force=True)
    path = os.path.join(tempfile.mkdtemp(), "a.flow")
    p.save(path)
    q = Project()
    q.open(path)
    assert q.nodes[f.id].align == "right"


def test_copy_paste_between_boards_and_as_picture(window, app):
    from PySide6.QtGui import QGuiApplication
    from flowboard import clipboard
    from flowboard.canvas import FlowScene
    from flowboard.model import Project
    p, S = window.project, window.scene
    boxes = [n.id for n in p.nodes.values() if n.kind == "box" and n.id in S.node_items
             and n.people][:1]
    boxes += [n.id for n in p.nodes.values() if n.kind == "box" and n.id in S.node_items
              and n.id not in boxes][:2]
    S.select_ids(boxes, [])
    inner = {e.id for e in p.edges.values() if e.src in boxes and e.dst in boxes}
    try:
        assert window.copy() == len(boxes)
        data = QGuiApplication.clipboard().mimeData()
        assert data.hasImage() and data.hasFormat("image/svg+xml")
        img = data.imageData()
        rect = S.node_items[boxes[0]].sceneBoundingRect()
        assert img.width() >= 2 * rect.width()                 # bigger than on screen
        assert sorted(S.selected_node_ids()) == sorted(boxes)  # selection kept

        n_before, e_before = len(p.nodes), len(p.edges)
        window.paste()                                          # same board
        assert len(p.nodes) == n_before + len(boxes)
        assert len(p.edges) == e_before + len(inner)
        p.undo()
        assert len(p.nodes) == n_before

        other = Project()                                       # another board
        scene2 = FlowScene(other)
        new = clipboard.paste(scene2)
        assert len(new) == len(boxes) and len(other.edges) == len(inner)
        texts = sorted(other.nodes[i].text for i in new)
        assert texts == sorted(p.nodes[i].text for i in boxes)
        first = p.nodes[boxes[0]]
        if first.people:                                         # people come across by name
            names = {pp.name for pp in other.people.values()}
            assert p.people[first.people[0]].name in names
    finally:
        S.clearSelection()
        # Leave nothing behind for Qt to tear down after the app has gone:
        # on Linux (offscreen) a picture left on the clipboard, or a stray
        # scene, crashes Python as it exits (exit code 139 on CI).
        QGuiApplication.clipboard().clear()
        if "scene2" in locals():
            scene2.clear()
            del scene2
        app.processEvents()


# ---------------------------------------------------------------- task tracking
def test_clicking_the_tick_circle_ticks_a_task_off(app):
    p, scene, view = _board(app)
    t = p.add_node("box", 0, 0, "M", text="Weld frame")
    item = scene.node_items[t.id]
    centre = view.mapFromScene(item.mapToScene(item._tick_rect().center()))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, centre)
    app.processEvents()
    assert p.nodes[t.id].done and not item.isSelected()         # ticked, not selected
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, centre)
    assert not p.nodes[t.id].done
    p.set_settings(undoable=False, show_ticks=False)              # hidden: the click selects instead
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, centre)
    assert not p.nodes[t.id].done
    p.add_node("note", 300, 0, text="no tick on notes")
    view.grab()


def test_gantt_done_column_is_a_tick_box(window):
    from flowboard.gantt import C_DONE
    p, g = window.project, window.gantt
    model = g.table.model()
    row = next(r for r, (k, i) in enumerate(model.rows) if k == "t")
    nid = model.rows[row][1]
    idx = model.index(row, C_DONE)
    assert model.flags(idx) & Qt.ItemIsUserCheckable
    assert model.data(idx, Qt.CheckStateRole) == Qt.Unchecked
    model.setData(idx, Qt.Checked, Qt.CheckStateRole)
    assert p.nodes[nid].done and model.data(idx, Qt.CheckStateRole) == Qt.Checked
    assert model.data(model.index(row, 1), Qt.FontRole).strikeOut()
    window.tabs.setCurrentWidget(g)
    g.grab()


def test_side_panel_edits_progress_priority_labels_checklist_and_notes(window):
    from PySide6.QtWidgets import QToolButton
    p, S = window.project, window.scene
    nid = next(n.id for n in p.nodes.values() if n.is_task)
    S.select_ids([nid])
    tb = window.panel.tracking
    assert tb.ids == [nid]
    tb.status.setCurrentIndex(tb.status.findData("doing"))
    tb.status.activated.emit(tb.status.currentIndex())
    assert p.nodes[nid].status == "doing"
    tb.priority.setCurrentIndex(tb.priority.findData("urgent"))
    tb.priority.activated.emit(tb.priority.currentIndex())
    assert p.nodes[nid].priority == "urgent"
    tb.new_label.setText("Machining")
    tb.new_label.returnPressed.emit()
    assert p.nodes[nid].labels == ["Machining"] and p.settings.labels[0][0] == "Machining"
    chip = next(w for w in tb.chips_host.findChildren(QToolButton) if w.text() == "Machining")
    chip.click()                                            # take it off again
    assert p.nodes[nid].labels == []
    tb.check_add.setText("Deburr edges")
    tb.check_add.returnPressed.emit()
    tb.check_add.setText("Anodise")
    tb.check_add.returnPressed.emit()
    assert p.nodes[nid].checklist == [["Deburr edges", False], ["Anodise", False]]
    tb.checklist.item(0).setCheckState(Qt.Checked)
    assert p.nodes[nid].checklist[0] == ["Deburr edges", True]
    assert "1 of 2" in tb.check_count.text()
    tb.notes.setPlainText("M6 tapped holes")
    assert p.nodes[nid].notes == "M6 tapped holes"
    window.toggle_done()                                    # X
    assert p.nodes[nid].done


# ---------------------------------------------------------------- tasks page and filters
def test_filter_bar_applies_to_all_three_pages(window):
    p = window.project
    tasks = [n for n in p.nodes.values() if n.is_task]
    target = tasks[2]
    window.filter_bar.search.setText(target.text.split()[0])
    shown = window.tasks.model.ids
    assert target.id in shown and len(shown) < len(tasks)
    assert window.gantt.layout_.task_rows() == [i for i in window.gantt.layout_.task_rows() if i in shown]
    assert window.scene.filter_ids == set(shown)
    assert "of" in window.filter_bar.count.text()
    window.scene.node_items[tasks[0].id].update()
    window.grab()                                          # faded boxes paint
    window.filter_bar.clear()
    assert window.scene.filter_ids is None and len(window.tasks.model.ids) == len(tasks)
    assert set(window.gantt.layout_.task_rows()) == {t.id for t in tasks}
    # the filter menu builds, and ticking an option filters
    window.filter_bar._build_menu()
    act = next(a for a in window.filter_bar.menu.actions() if a.text() == "Completed")
    act.trigger()
    assert window.tasks.model.ids == []
    p.set_done([target.id])
    window.apply_filter()
    assert window.tasks.model.ids == [target.id]


def test_tasks_board_drag_between_columns_changes_the_task(window):
    p, t = window.project, window.tasks
    window.tabs.setCurrentWidget(t)
    t._set_group("status")
    cols = {lst.key: lst for lst in t.columns}
    assert set(cols) == {"todo", "doing", "done"}
    nid = cols["todo"].item(0).data(Qt.UserRole)
    t.move_cards([nid], "todo", "done")                    # what a drop does
    assert p.nodes[nid].done
    t._set_group("priority")
    t.move_cards([nid], "medium", "urgent")
    assert p.nodes[nid].priority == "urgent"
    person = next(iter(p.people.values()))
    t._set_group("person")
    before = list(p.nodes[nid].people)
    t.move_cards([nid], before[0] if before else -1, person.id)
    assert person.id in p.nodes[nid].people
    t._set_group("label")
    p.add_label("Welding")
    t.move_cards([nid], None, "Welding")
    assert p.nodes[nid].labels == ["Welding"]
    t._set_group("due")
    t.move_cards([nid], "none", "tomorrow")
    from datetime import date, timedelta
    assert p.nodes[nid].deadline == date.today() + timedelta(days=1)
    t._set_group("section")
    sec = p.add_section("Finishing")
    t.move_cards([nid], None, sec.id)
    assert p.nodes[nid].section == sec.id
    # add a task from a column, edit it in the details pane
    t.add_task(sec.id)
    new = t.selected[0]
    assert p.nodes[new].section == sec.id and not p.nodes[new].on_flow
    t.d_title.setText("Polish")
    t.d_title.textEdited.emit("Polish")
    assert p.nodes[new].text == "Polish"
    t.grab()
    # list view: tick box and sorting
    t.view_buttons.button(0).click()
    model = t.model
    row = model.ids.index(new)
    model.setData(model.index(row, 0), Qt.Checked, Qt.CheckStateRole)
    assert p.nodes[new].done
    t.table.sortByColumn(3, Qt.AscendingOrder)             # by priority
    t.grab()


def test_clicking_a_card_circle_ticks_it(window):
    from PySide6.QtCore import QPoint
    p, t = window.project, window.tasks
    window.tabs.setCurrentWidget(t)
    t._set_group("status")
    lst = next(l for l in t.columns if l.key == "todo")
    it = lst.item(0)
    nid = it.data(Qt.UserRole)
    from flowboard.tasks import CardDelegate
    c = CardDelegate.tick_rect(lst.visualItemRect(it), p.nodes[nid]).center()
    QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(int(c.x()), int(c.y())))
    assert p.nodes[nid].done


# ---------------------------------------------------------------- month views
def test_calendar_month_view_shows_and_moves_tasks(window):
    from datetime import date
    p, t = window.project, window.tasks
    window.tabs.setCurrentWidget(t)
    t.resize(1300, 800)
    nid = next(n.id for n in p.nodes.values() if n.is_task and n.start)
    n = p.nodes[nid]
    t.show_calendar(n.start)
    grid = t.calendar.grid
    grid.resize(900, 640)
    grid.repaint()
    assert any(h[1] == nid for h in grid._hits)            # the task has a bar this month
    assert t.calendar.title.text() == n.start.strftime("%B %Y")
    old_start, length = n.start, p.calendar().workdays_between(n.start, p.end_date(nid))
    target = date(n.start.year, n.start.month, 1)
    target = target.replace(day=min(28, old_start.day + 7))
    grid.drop(nid, "bar", target)                          # what a drag does
    moved = p.nodes[nid]
    assert moved.start == p.calendar().next_workday(target)
    assert p.calendar().workdays_between(moved.start, p.end_date(nid)) == length   # same length
    # a task with only a due date is a chip you can drag
    due_only = p.add_task("Send invoice")
    p.update_node(due_only.id, deadline=target)
    grid.repaint()
    assert any(h[1] == due_only.id and h[2] == "due" for h in grid._hits)
    grid.drop(due_only.id, "due", target.replace(day=target.day + 1))
    assert p.nodes[due_only.id].deadline.day == target.day + 1
    # clicking a bar selects it; double-clicking an empty day adds a task there
    grid.task_clicked.emit(nid, False)
    assert t.selected == [nid]
    before = len(p.nodes)
    grid.add_task_on.emit(target)
    assert len(p.nodes) == before + 1 and p.nodes[t.selected[0]].start == target
    t.calendar.step(1)
    assert t.calendar.grid.month.month == (target.month % 12) + 1
    t.grab()


def test_gantt_month_view(window):
    from datetime import date
    g, s = window.gantt, window.project.settings
    window.tabs.setCurrentWidget(g)
    g.month_step(0)
    first = date.today().replace(day=1)
    assert g.shown_month() == first and s.gantt_start == first.isoformat()
    g.month_step(1)
    nxt = g.shown_month()
    assert nxt > first and nxt.day == 1
    g.month_step(-1)
    assert g.shown_month() == first
    g.refresh()                                            # (normally a moment later)
    g.fit.click()
    assert g.shown_month() is None and s.gantt_start is None


# ---------------------------------------------------------------- sprints
def test_sprints_view_board_and_filter(window):
    p, t = window.project, window.tasks
    window.tabs.setCurrentWidget(t)
    t.view_buttons.button(3).click()
    sv = t.sprints
    sv.b_add.click()
    sid = sv.current()
    assert sid in p.sprints and sv.name.text() == p.sprints[sid].name
    sv.name.setText("Prototype sprint")
    sv.name.textEdited.emit("Prototype sprint")
    assert p.sprints[sid].name == "Prototype sprint"
    # board grouped by sprint: drag two tasks in
    t.view_buttons.button(1).click()
    t._set_group("sprint")
    keys = [lst.key for lst in t.columns]
    assert keys == [None, sid]
    ids = [n.id for n in p.nodes.values() if n.is_task][:3]
    t.move_cards(ids, None, sid)
    assert all(p.nodes[i].sprint == sid for i in ids)
    # filter to the current sprint
    p.start_sprint(sid)
    window.show_sprint_tasks(sid)
    assert sorted(t.model.ids) == sorted(ids)
    window.filter_bar.clear()
    # tick one off, then complete the sprint: the rest go to the backlog
    p.set_done([ids[0]])
    t.view_buttons.button(3).click()
    sv.select(sid)
    sv.refresh()
    assert "1 of 3" in sv.summary.text()
    sv.grab()
    moved = sv.complete(move_to=None)
    assert sorted(moved) == sorted(ids[1:]) and all(p.nodes[i].sprint is None for i in ids[1:])
    assert p.sprints[sid].state == "closed"
    sv.refresh()
    assert sv.velocity.rows and sv.velocity.rows[0][0] == "Prototype sprint"
    sv.grab()
    # the details pane can put a task in a sprint
    s2 = p.add_sprint("Next")
    t.selected = [ids[1]]
    t.view_buttons.button(0).click()
    t._load_details()
    t.d_sprint.setCurrentIndex(t.d_sprint.findData(s2.id))
    t.d_sprint.activated.emit(t.d_sprint.currentIndex())
    assert p.nodes[ids[1]].sprint == s2.id


def test_copy_paste_duplicate_and_csv_carry_task_tracking(window, tmp_path, monkeypatch):
    import csv
    from flowboard import clipboard
    from flowboard.canvas import FlowScene
    from flowboard.model import Project
    p, S = window.project, window.scene
    nid = next(n.id for n in p.nodes.values() if n.is_task)
    p.add_label("Welding", "#E11D48")
    p.update_node(nid, priority="urgent", labels=["Welding"], notes="TIG",
                  checklist=[["tack", True], ["weld", False]])
    p.set_done([nid])
    payload = clipboard.items_to_json(p, {nid}, set())
    other = Project()                                   # paste into a different board
    new = clipboard.add_items(FlowScene(other), payload)
    n = other.nodes[new[0]]
    assert (n.priority, n.labels, n.notes, n.status) == ("urgent", ["Welding"], "TIG", "done")
    assert other.label_color("Welding") == "#E11D48" and n.done_on == p.nodes[nid].done_on
    S.select_ids([nid])
    S.duplicate_selected()                             # a duplicate starts fresh but keeps details
    dup = p.nodes[S.selected_node_ids()[0]]
    assert dup.priority == "urgent" and dup.status == "todo" and dup.checklist[0] == ["tack", False]
    out = str(tmp_path / "tasks.csv")
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (out, ""))
    window.export_csv()
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    row = next(r for r in rows if int(r["ID"]) == nid)
    assert (row["Progress"], row["Priority"], row["Labels"], row["Checklist"]) == \
           ("Completed", "Urgent", "Welding", "1/2")
