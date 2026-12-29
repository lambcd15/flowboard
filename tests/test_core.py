"""Tests for scheduling, arrow routing, storage and the project model.

Run from the flowboard folder:   python -m pytest
"""
import os
from datetime import date

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from flowboard import routing, schedule
from flowboard.schedule import Calendar

MON = date(2026, 11, 30)   # a Monday
FRI = date(2026, 12, 4)


# ------------------------------------------------------------------ calendar
def test_end_date_skips_weekend():
    cal = Calendar(skip_weekends=True)
    assert cal.end_date(MON, 1) == MON
    assert cal.end_date(MON, 5) == FRI
    assert cal.end_date(FRI, 2) == date(2026, 12, 7)      # Fri + Mon


def test_end_date_calendar_days():
    cal = Calendar(skip_weekends=False)
    assert cal.end_date(FRI, 3) == date(2026, 12, 6)


def test_start_on_weekend_moves_to_monday():
    cal = Calendar()
    assert cal.end_date(date(2026, 12, 5), 1) == date(2026, 12, 7)


def test_holidays_are_skipped():
    cal = Calendar(holidays={date(2026, 12, 25)})
    # Thu 24, (Fri 25 holiday), Mon 28
    assert cal.end_date(date(2026, 12, 24), 2) == date(2026, 12, 28)


def test_workdays_between_round_trips_end_date():
    cal = Calendar()
    for dur in range(1, 15):
        assert cal.workdays_between(MON, cal.end_date(MON, dur)) == dur


# ---------------------------------------------------------------- dependency
def test_dependencies_walk_through_non_tasks():
    # 1 -> 9 (a note) -> 2
    assert schedule.task_dependencies([1, 2], [(1, 9), (9, 2)]) == [(1, 2)]


def test_topo_order_and_loop_detection():
    order, ignored = schedule.topo_order([1, 2, 3], [(1, 2), (2, 3), (3, 1)])
    assert sorted(order) == [1, 2, 3]
    assert len(ignored) == 1


def test_topo_order_tiebreak_by_key():
    order, _ = schedule.topo_order([1, 2, 3], [], sort_key=lambda i: -i)
    assert order == [3, 2, 1]


def test_auto_schedule_pushes_followers_and_fills_gaps():
    cal = Calendar()
    tasks = {1: (MON, 3), 2: (None, 2), 3: (MON, 1)}
    deps = [(1, 2), (2, 3)]
    ch = schedule.auto_schedule(tasks, deps, cal, MON)
    assert ch[2] == date(2026, 12, 3)        # Thu, after Mon-Wed
    assert ch[3] == date(2026, 12, 7)        # Mon, after Thu-Fri


def test_auto_schedule_never_pulls_earlier():
    cal = Calendar()
    later = date(2026, 12, 14)
    ch = schedule.auto_schedule({1: (MON, 1), 2: (later, 1)}, [(1, 2)], cal, MON)
    assert ch == {}


def test_auto_schedule_without_fill_leaves_unscheduled():
    cal = Calendar()
    ch = schedule.auto_schedule({1: (MON, 1), 2: (None, 1)}, [(1, 2)], cal, MON,
                                fill_unscheduled=False)
    assert ch == {}


def test_conflicts():
    cal = Calendar()
    tasks = {1: (MON, 3), 2: (date(2026, 12, 2), 1)}
    assert schedule.conflicts(tasks, [(1, 2)], cal) == {(1, 2)}


# ------------------------------------------------------------------- routing
def test_route_straight_down_when_aligned():
    pts = routing.route((0, 0, 200, 100), (0, 200, 200, 100))
    assert pts == [(100, 100), (100, 200)]


def test_route_elbow_to_side_branch():
    # like the example: parent in the middle, child below and to the right
    pts = routing.route((400, 0, 200, 100), (800, 200, 200, 100))
    assert pts == [(600, 50), (900, 50), (900, 200)]


def test_route_vh_style():
    pts = routing.route((800, 0, 200, 100), (400, 200, 200, 100), "vh")
    assert pts == [(900, 100), (900, 250), (600, 250)]


def test_route_side_by_side():
    pts = routing.route((0, 0, 100, 100), (300, 0, 100, 100))
    assert pts == [(100, 50), (300, 50)]


def test_rounded_segments_has_curve_at_corner():
    cmds = routing.rounded_segments([(0, 0), (100, 0), (100, 100)], 12)
    assert [c[0] for c in cmds] == ["M", "L", "Q", "L"]


# --------------------------------------------------------- model and storage
@pytest.fixture
def project():
    from PySide6.QtWidgets import QApplication   # widget tests share this app
    QApplication.instance() or QApplication([])
    from flowboard.model import Project
    return Project()


def test_undo_redo(project):
    n = project.add_node(x=10, y=20)
    project.update_node(n.id, text="Hello")
    assert project.nodes[n.id].text == "Hello"
    project.undo()
    assert project.nodes[n.id].text == ""
    project.redo()
    assert project.nodes[n.id].text == "Hello"


def test_typing_is_one_undo_step(project):
    n = project.add_node()
    for t in ["H", "He", "Hel", "Hell", "Hello"]:
        project.update_node(n.id, coalesce=("text", n.id), text=t)
    project.undo()
    assert project.nodes[n.id].text == ""


def test_no_duplicate_or_self_edges(project):
    a, b = project.add_node(), project.add_node()
    assert project.add_edge(a.id, b.id)
    assert project.add_edge(a.id, b.id) is None
    assert project.add_edge(a.id, a.id) is None
    assert project.add_edge(b.id, a.id)   # opposite direction is allowed


def test_delete_node_removes_its_edges(project):
    a, b = project.add_node(), project.add_node()
    project.add_edge(a.id, b.id)
    project.delete([a.id])
    assert project.edges == {}


def test_auto_shift_pushes_dependant(project):
    a = project.add_node(start=MON, duration=3)
    b = project.add_node(start=MON, duration=1)
    project.add_edge(a.id, b.id)
    assert project.nodes[b.id].start == date(2026, 12, 3)
    project.update_node(a.id, duration=5)
    assert project.nodes[b.id].start == date(2026, 12, 7)


def test_delete_person_unassigns(project):
    p = project.add_person("Sam")
    n = project.add_node(people=[p.id])
    project.delete_person(p.id)
    assert project.nodes[n.id].people == []


def test_save_load_round_trip(project, tmp_path):
    p = project.add_person("Alex", "#ff0000")
    a = project.add_node(text="Research lights", start=MON, duration=4, people=[p.id],
                         color="#DBEAFE", progress=50)
    b = project.add_node(kind="note", x=300, text="A note")
    project.add_edge(a.id, b.id, label="then", style="vh", dependency=False)
    project.set_settings(title="Camera rig", holidays=["2026-12-25"])
    path = str(tmp_path / "board.flow")
    project.save(path)
    project.save(path)                       # second save creates a .bak
    assert os.path.exists(path + ".bak")

    from flowboard.model import Project
    other = Project()
    other.open(path)
    assert other.to_dict() == project.to_dict()
    assert not other.dirty


def test_route_around_right_for_feedback_loop():
    pts = routing.route((500, 1000, 140, 60), (500, 200, 200, 100), "around_r")
    assert pts == [(640, 1030), (740, 1030), (740, 250), (700, 250)]


def test_auto_route_avoids_a_box_in_the_way():
    s, t = (0, 0, 100, 50), (300, 300, 200, 50)
    plain = routing.route(s, t)                       # across, then down
    blocker = (150, 0, 100, 50)                       # sits on that path
    assert routing._hits(plain, blocker)
    pts = routing.route(s, t, obstacles=[blocker])
    assert not routing._hits(pts, blocker)



def test_layered_layout_orders_by_dependency():
    from flowboard.layout import layered_layout
    pos = layered_layout([1, 2, 3, 4], [(1, 2), (1, 3), (2, 4), (3, 4)], lambda i: i)
    assert pos[1][1] < pos[2][1] == pos[3][1] < pos[4][1]
    assert pos[2][0] != pos[3][0]
    assert abs(pos[1][0] - (pos[2][0] + pos[3][0]) / 2) < 1     # parent centred over children


def test_sections_save_and_load(project, tmp_path):
    a = project.add_task("Gantt only", start=MON)
    sec = project.add_section("Phase 1", node_ids=[a.id])
    project.update_section(sec.id, collapsed=True)
    project.set_settings(gantt_start="2026-01-01", gantt_end="2027-12-31")
    path = str(tmp_path / "s.flow")
    project.save(path)
    from flowboard.model import Project
    other = Project()
    other.open(path)
    assert other.to_dict() == project.to_dict()
    assert other.nodes[a.id].on_flow is False and other.sections[sec.id].collapsed


# ------------------------------------------------------------------ due dates
def test_start_for_end_plans_backwards():
    cal = Calendar()
    assert cal.start_for_end(FRI, 5) == MON
    assert cal.start_for_end(date(2026, 12, 6), 1) == FRI        # Sunday due -> Friday
    for dur in range(1, 12):
        assert cal.end_date(cal.start_for_end(FRI, dur), dur) == FRI


def test_slack_and_late(project):
    a = project.add_node(start=MON, duration=3, deadline=FRI)          # ends Wed
    assert project.slack(a.id) == 2
    project.update_node(a.id, duration=7)                              # ends next Tue
    assert project.slack(a.id) == -2 and project.late_tasks() == [a.id]
    project.schedule_to_due([a.id])
    assert project.end_date(a.id) == FRI and project.slack(a.id) == 0


def test_target_date(project):
    a = project.add_node(start=MON, duration=10)
    project.set_settings(target_date="2026-12-09")
    assert project.past_target() == [a.id]


def test_due_dates_save(project, tmp_path):
    a = project.add_node(start=MON, deadline=FRI, show_dates="hide")
    path = str(tmp_path / "d.flow")
    project.save(path)
    from flowboard.model import Project
    other = Project()
    other.open(path)
    assert other.nodes[a.id].deadline == FRI and other.nodes[a.id].show_dates == "hide"


# --------------------------------------------------------- manual arrow routes
def test_port_follows_the_bend():
    box = (0, 0, 100, 50)
    assert routing.port(box, (40, 200)) == (40, 50)       # below -> bottom
    assert routing.port(box, (300, 20)) == (100, 20)      # beside -> side
    assert routing.port(box, (100, 30)) == (100, 30)      # on the edge -> right there


def test_drag_horizontal_segment_moves_only_vertically():
    s, t = (0, 0, 100, 50), (300, 300, 100, 50)
    pts = routing.route(s, t)                              # (100,25)->(350,25)->(350,300)
    i = routing.nearest_segment(pts, (200, 25))
    wps = routing.drag_segment(pts, i, 37, 15)             # sideways part ignored
    full = routing.manual_route(s, t, wps)
    assert full[0] == (100, 40) and full[1] == (100, 40) or full[0][1] == 40
    assert all(abs(p[1] - 40) < 1e-6 for p in full[:2])
    assert full[-1] == (350, 300)                          # still lands on the target top


def test_drag_straight_arrow_makes_a_jog_and_tidy_cleans_up():
    s, t = (0, 0, 200, 100), (0, 300, 200, 100)
    pts = routing.route(s, t)                              # straight down at x=100
    wps = routing.drag_segment(pts, 0, 40, 0)
    full = routing.manual_route(s, t, wps)
    assert full[0] == (140, 100) and full[-1] == (140, 300)
    assert routing.tidy(s, t, wps) == []  or all(p[0] == 140 for p in routing.manual_route(s, t, routing.tidy(s, t, wps)))


def test_tidy_removes_redundant_bends():
    s, t = (0, 0, 100, 50), (300, 0, 100, 50)
    wps = [(150, 25), (200, 25), (250, 25)]
    assert routing.tidy(s, t, wps) == [] or len(routing.tidy(s, t, wps)) < 3


def test_crossing_detection():
    assert routing.crossing((0, 5), (10, 5), (5, 0), (5, 10)) == (5, 5)
    assert routing.crossing((0, 5), (10, 5), (10, 0), (10, 10)) is None     # touches the end
    assert routing.crossing((0, 5), (10, 5), (2, 5), (8, 5)) is None        # shared trunk
    gaps = routing.crossings({1: [(0, 50), (100, 50)], 2: [(50, 0), (50, 100)]})
    assert gaps == {1: [(50, 50)], 2: []}                                   # horizontal one gaps


def test_touches_box():
    assert routing.touches_box([(0, 50), (300, 50)], (100, 0, 100, 100))     # passes behind
    assert routing.touches_box([(0, 102), (300, 102)], (100, 0, 100, 100))   # skims the edge
    assert not routing.touches_box([(0, 150), (300, 150)], (100, 0, 100, 100))


# ----------------------------------------------------------- Gantt row order
def test_place_tasks_sets_a_lasting_order(project):
    a, b, c = (project.add_node(text=t) for t in "abc")
    project.add_edge(a.id, b.id)
    assert project.gantt_groups()[None] == [a.id, b.id, c.id]
    project.place_tasks([c.id], None, a.id)               # c to the top
    assert project.gantt_groups()[None] == [c.id, a.id, b.id]
    d = project.add_node(text="d")                        # new tasks go to the bottom
    assert project.gantt_groups()[None][-1] == d.id
    sec = project.add_section("S")
    project.place_tasks([a.id], sec.id, None)             # into a section
    assert project.nodes[a.id].section == sec.id
    project.reset_row_order()
    assert all(n.row is None for n in project.nodes.values())
    project.undo()
    assert project.nodes[c.id].row is not None


def test_row_order_saves(project, tmp_path):
    a, b = project.add_node(text="a"), project.add_node(text="b")
    project.place_tasks([b.id], None, a.id)
    path = str(tmp_path / "r.flow")
    project.save(path)
    from flowboard.model import Project
    other = Project()
    other.open(path)
    assert other.gantt_groups()[None] == [b.id, a.id]


# ------------------------------------------------- overlaps and parallel links
def test_add_workdays():
    cal = Calendar()
    assert cal.add_workdays(FRI, 1) == date(2026, 12, 7)        # next working day
    assert cal.add_workdays(FRI, 0) == FRI
    assert cal.add_workdays(FRI, -1) == date(2026, 12, 3)
    assert cal.overlap_days(MON, 5, date(2026, 12, 3)) == 2     # Thu+Fri


def test_dragging_into_a_predecessor_keeps_and_flags_the_overlap(project):
    a = project.add_node(start=MON, duration=5)                 # Mon-Fri
    b = project.add_node(start=MON, duration=2)
    e = project.add_edge(a.id, b.id)                            # pushed to next Mon
    assert project.nodes[b.id].start == date(2026, 12, 7)
    project.update_node(b.id, start=date(2026, 12, 3))          # user drags it to Thu
    assert project.nodes[b.id].start == date(2026, 12, 3)       # not pushed back
    assert project.edges[e.id].lag == -2
    assert project.overlaps() == {(a.id, b.id): 2}
    project.update_node(a.id, duration=6)                       # a grows a day...
    assert project.nodes[b.id].start == date(2026, 12, 4)       # ...b keeps 2 days overlap
    project.update_node(b.id, start=date(2026, 12, 14))         # dragged clear: overlap gone
    assert project.edges[e.id].lag == 0 and project.overlaps() == {}


def test_parallel_links_allow_overlap_without_flag(project):
    a = project.add_node(start=MON, duration=5)
    b = project.add_node(start=MON, duration=2)
    e = project.add_edge(a.id, b.id, link="par")
    assert project.nodes[b.id].start == MON                     # not pushed
    assert project.overlaps() == {}
    assert (a.id, b.id) in project.dependencies()               # still orders the rows
    project.update_edge(e.id, link="seq")                       # back to sequential
    assert project.nodes[b.id].start == date(2026, 12, 7)


def test_auto_schedule_respects_overlap(project):
    a = project.add_node(start=MON, duration=5)
    b = project.add_node(duration=2)
    project.add_edge(a.id, b.id, lag=-1)
    project.auto_schedule(MON)
    assert project.nodes[b.id].start == FRI                     # starts on a's last day


# ---------------------------------------------------------------- task tracking
from flowboard.model import Project  # noqa: E402  (after the Qt platform is set)


def test_ticking_off_keeps_status_progress_and_done_date_in_step():
    from datetime import date
    p = Project()
    t = p.add_node("box", 0, 0, text="Weld frame")
    assert t.status == "todo" and t.progress == 0 and t.done_on is None
    p.set_done([t.id])
    assert t.status == "done" and t.progress == 100 and t.done_on == date.today()
    p.set_done([t.id], False)
    assert t.status == "todo" and t.progress == 0 and t.done_on is None
    p.update_node(t.id, progress=40)
    assert t.status == "doing"
    p.update_node(t.id, progress=100)
    assert t.status == "done" and t.done_on == date.today()
    p.update_node(t.id, status="doing")                       # un-tick a finished task
    assert t.progress == 50 and t.done_on is None
    p.undo()
    assert p.nodes[t.id].status == "done"          # undo rebuilds the task objects


def test_labels_priority_checklist_and_notes_save_and_load(tmp_path):
    p = Project()
    t = p.add_node("box", 0, 0, text="Order steel")
    p.add_label("Purchasing")
    p.add_label("Urgent client")
    assert len({c for _, c in p.settings.labels}) == 2        # each label gets its own colour
    p.update_node(t.id, labels=["Purchasing", "Purchasing", "Urgent client"], priority="urgent",
                  checklist=[["Get quote", True], ["Raise PO", False]], notes="Grade 350")
    assert t.labels == ["Purchasing", "Urgent client"]
    p.rename_label("Purchasing", "Buying")
    assert t.labels == ["Buying", "Urgent client"]
    p.set_labels([["Buying", "#16A34A"]])                     # removing a label takes it off tasks
    assert t.labels == ["Buying"] and p.label_color("Buying") == "#16A34A"
    p.set_done([t.id])
    path = str(tmp_path / "t.flow")
    p.save(path)
    q = Project()
    q.open(path)
    u = q.nodes[t.id]
    assert (u.labels, u.priority, u.checklist, u.notes, u.status, u.done_on) == \
           (["Buying"], "urgent", [["Get quote", True], ["Raise PO", False]], "Grade 350",
            "done", t.done_on)
    assert q.settings.labels == [["Buying", "#16A34A"]]


def test_old_files_count_100_percent_tasks_as_done():
    p = Project()
    p._load_dict({"next_id": 3, "settings": {}, "people": [], "sections": [],
                  "nodes": [dict(id=1, kind="box", progress=100, status="done"),
                            dict(id=2, kind="box", progress=30)], "edges": []})
    assert p.nodes[1].done and p.nodes[2].status == "todo"


# ---------------------------------------------------------------- search and filters
def test_filters_match_like_planner():
    from datetime import date, timedelta
    from flowboard.filters import NO_SECTION, UNASSIGNED, TaskFilter
    today = date(2026, 12, 30)                    # a Wednesday
    p = Project()
    sam = p.add_person("Sam")
    jo = p.add_person("Jo")
    sec = p.add_section("Machining")
    p.add_label("Purchasing")
    a = p.add_node("box", 0, 0, text="Order steel plate", deadline=today - timedelta(days=1))
    b = p.add_node("box", 300, 0, text="Mill brackets", section=sec.id, deadline=today)
    c = p.add_node("box", 600, 0, text="Anodise", deadline=today + timedelta(days=6))
    d = p.add_node("note", 0, 300, text="a note is never a task")
    p.update_node(a.id, people=[sam.id], labels=["Purchasing"], priority="urgent",
                  checklist=[["ring supplier", False]])
    p.update_node(b.id, people=[jo.id], notes="use the 6061 offcuts")
    p.set_done([c.id])
    m = lambda **kw: sorted(TaskFilter(**kw).apply(p, today))     # (apply gives Gantt order)
    assert m() == [a.id, b.id, c.id] and d.id not in m()
    assert m(text="steel") == [a.id]
    assert m(text="ring") == [a.id]                       # checklist items are searched
    assert m(text="6061") == [b.id]                       # notes too
    assert m(text="sam") == [a.id]                        # and people's names
    assert m(text="machining") == [b.id]                  # and the section
    assert m(text=f"#{c.id}") == [c.id]
    assert m(text="mill brackets") == [b.id] and m(text="mill steel") == []
    assert m(statuses={"done"}) == [c.id]
    assert m(hide_done=True) == [a.id, b.id]
    assert m(priorities={"urgent"}) == [a.id]
    assert m(people={jo.id}) == [b.id]
    assert m(people={UNASSIGNED}) == [c.id]
    assert m(people={sam.id, jo.id}) == [a.id, b.id]      # any of the chosen people
    assert m(labels={"Purchasing"}) == [a.id]
    assert m(sections={sec.id}) == [b.id]
    assert m(sections={NO_SECTION}) == [a.id, c.id]
    assert m(due="late") == [a.id]
    assert m(due="today") == [b.id]
    assert m(due="next_week") == [c.id]
    assert m(due="this_week") == [a.id, b.id]
    assert m(due="none") == []
    assert m(priorities={"urgent"}, people={jo.id}) == []  # every condition must hold
    assert TaskFilter().active() is False and TaskFilter(hide_done=True).active()


def test_due_buckets_for_the_board():
    from datetime import date
    from flowboard.filters import bucket_date, due_bucket
    wed = date(2026, 12, 30)
    assert due_bucket(None, False, wed) == "none"
    assert due_bucket(date(2026, 12, 29), False, wed) == "late"
    assert due_bucket(date(2026, 12, 29), True, wed) == "this_week"    # done: not late
    assert due_bucket(wed, False, wed) == "today"
    assert due_bucket(date(2026, 12, 31), False, wed) == "tomorrow"
    assert due_bucket(date(2027, 1, 3), False, wed) == "this_week"     # Sunday
    assert due_bucket(date(2027, 1, 8), False, wed) == "next_week"
    assert due_bucket(date(2027, 2, 1), False, wed) == "later"
    assert bucket_date("this_week", wed) == date(2027, 1, 1)           # Friday
    assert bucket_date("next_week", wed) == date(2027, 1, 8)
    assert bucket_date("none", wed) is None


# ---------------------------------------------------------------- months and calendar layout
def test_month_maths():
    from datetime import date
    from flowboard.months import add_months, month_bounds, month_grid
    assert month_bounds(date(2027, 2, 14)) == (date(2027, 2, 1), date(2027, 2, 28))
    assert month_bounds(date(2028, 2, 3)) == (date(2028, 2, 1), date(2028, 2, 29))   # leap year
    assert add_months(date(2026, 12, 29), 1) == date(2027, 1, 1)
    assert add_months(date(2027, 1, 31), -1) == date(2026, 12, 1)
    assert add_months(date(2027, 1, 5), -13) == date(2025, 12, 1)
    g = month_grid(2027, 1)
    assert len(g) == 6 and all(len(w) == 7 for w in g)
    assert g[0][0] == date(2026, 12, 28) and g[0][0].weekday() == 0      # Monday first
    assert date(2027, 1, 31) in [d for w in g for d in w]


def test_week_lanes_stack_overlapping_bars():
    from datetime import date
    from flowboard.months import week_lanes
    week = [date(2027, 1, 4 + i) for i in range(7)]        # Mon 4 .. Sun 10 Jan
    spans = [(1, date(2027, 1, 4), date(2027, 1, 8)),      # Mon-Fri
             (2, date(2027, 1, 6), date(2027, 1, 6)),      # Wed (overlaps 1)
             (3, date(2027, 1, 9), date(2027, 1, 9)),      # Sat (free in lane 0)
             (4, date(2026, 12, 30), date(2027, 1, 5)),    # from last week, ends Tue
             (5, date(2027, 2, 1), date(2027, 2, 2))]      # another month: not shown
    got = {i: (lane, c0, c1) for i, lane, c0, c1 in week_lanes(spans, week)}
    assert 5 not in got
    assert got[1] == (0, 0, 4)                             # the longer bar gets the top lane
    assert got[4] == (1, 0, 1)                             # clipped to this week
    assert got[2][0] not in (got[1][0],) and got[2][1:] == (2, 2)
    assert got[3] == (0, 5, 5)
    # no two bars share a lane on the same day
    cells = {}
    for i, (lane, c0, c1) in got.items():
        for c in range(c0, c1 + 1):
            assert (lane, c) not in cells
            cells[(lane, c)] = i


# ---------------------------------------------------------------- sprints
def test_sprints_backlog_complete_and_roll_over(tmp_path):
    from datetime import date, timedelta
    p = Project()
    s1 = p.add_sprint("Sprint 1", start=date(2027, 1, 4))           # Monday
    assert (s1.start, s1.end) == (date(2027, 1, 4), date(2027, 1, 15))   # two weeks to Friday
    s2 = p.add_sprint()
    assert s2.start == date(2027, 1, 18) and s2.name == "Sprint 2"  # Monday after sprint 1
    a = p.add_node("box", 0, 0, text="a", duration=3)
    b = p.add_node("box", 300, 0, text="b", duration=2)
    c = p.add_node("box", 600, 0, text="c")                         # stays in the backlog
    p.update_many({a.id: {"sprint": s1.id}, b.id: {"sprint": s1.id}})
    assert sorted(p.sprint_tasks(s1.id)) == [a.id, b.id] and c.sprint is None
    p.start_sprint(s1.id)
    assert p.active_sprint().id == s1.id
    p.start_sprint(s2.id)                                           # only one active at a time
    assert p.sprints[s1.id].state == "planned" and p.active_sprint().id == s2.id
    p.start_sprint(s1.id)
    p.set_done([a.id])
    moved = p.complete_sprint(s1.id, move_to=s2.id)
    assert moved == [b.id] and p.nodes[b.id].sprint == s2.id and p.nodes[a.id].sprint == s1.id
    sp = p.sprints[s1.id]
    assert sp.state == "closed" and sorted(sp.members) == [a.id, b.id]
    assert sorted(p.sprint_tasks(s1.id)) == [a.id, b.id]            # still counts for its history
    assert p.velocity() == [("Sprint 1", 5.0, 3.0)]                 # working days committed / done
    assert p.velocity("tasks") == [("Sprint 1", 2.0, 1.0)]
    path = str(tmp_path / "s.flow")
    p.save(path)
    q = Project()
    q.open(path)
    assert q.sprints[s1.id].members == sp.members and q.sprints[s1.id].state == "closed"
    assert q.nodes[b.id].sprint == s2.id and q.sprints[s2.id].start == s2.start
    p.delete_sprint(s2.id)
    assert p.nodes[b.id].sprint is None                             # back to the backlog
    p.undo()
    assert p.nodes[b.id].sprint == s2.id


def test_burndown_follows_completion_dates():
    from datetime import date
    p = Project()
    sp = p.add_sprint("S", start=date(2027, 1, 4), weeks=1)          # Mon 4 .. Fri 8 Jan
    a = p.add_node("box", 0, 0, text="a", duration=2)
    b = p.add_node("box", 300, 0, text="b", duration=3)
    p.update_many({a.id: {"sprint": sp.id}, b.id: {"sprint": sp.id}})
    p.set_done([a.id])
    p.update_node(a.id, done_on=date(2027, 1, 5))                    # finished on Tuesday
    bd = p.burndown(sp.id, today=date(2027, 1, 6))
    assert [d for d, _, _ in bd] == [date(2027, 1, 4 + k) for k in range(5)]
    assert [r for _, r, _ in bd] == [5, 3, 3, None, None]           # future days: no line yet
    assert bd[0][2] == 4.0 and bd[-1][2] == 0.0                     # ideal: 5 → 0 over 5 working days
    assert [r for _, r, _ in p.burndown(sp.id, "tasks", today=date(2027, 1, 8))] == [2, 1, 1, 1, 1]
