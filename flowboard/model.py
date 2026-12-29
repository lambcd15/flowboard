"""The board's data: boxes, notes, arrows, people and settings.

`Project` is the single source of truth.  The flowchart page and the Gantt
page never talk to each other directly; they both edit the Project and both
redraw when it emits a change signal.  That is what keeps the two views in
sync whichever one you edit in.

Every edit goes through a Project method, which:
  1. records an undo snapshot,
  2. changes the data,
  3. emits a signal so the views redraw.
"""
from __future__ import annotations

import colorsys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from datetime import date

from PySide6.QtCore import QObject, Signal

from . import schedule, storage

DEFAULT_BOX_COLOR = "#FFFFFF"
DEFAULT_NOTE_COLOR = "#FFF3B0"
DEFAULT_EDGE_COLOR = "#78889A"
DEFAULT_FRAME_COLOR = "#E0E7FF"
TITLE_ALIGN = {"left": "Top left", "center": "Top centre", "right": "Top right"}
LINE_STYLES = {"solid": "Solid", "dashed": "Dashed", "dotted": "Dotted"}

# Preset box sizes in board units (1 unit = 1 pixel at 100% zoom).
BOX_SIZES = {"S": (140, 60), "M": (200, 100), "L": (260, 140), "W": (320, 80)}
NOTE_SIZE = (180, 120)
MIN_W, MIN_H = 60, 30

PALETTE = [  # (name, fill) – soft colours that print well and keep text readable
    ("White", "#FFFFFF"), ("Blue", "#DBEAFE"), ("Green", "#DCFCE7"),
    ("Yellow", "#FEF9C3"), ("Orange", "#FFEDD5"), ("Red", "#FEE2E2"),
    ("Purple", "#EDE9FE"), ("Grey", "#E5E7EB"), ("Teal", "#CCFBF1"),
]
PEOPLE_COLORS = ["#3B82F6", "#10B981", "#F59E0B", "#EF4444", "#8B5CF6",
                 "#EC4899", "#14B8A6", "#F97316", "#6366F1", "#84CC16"]
# Planner-style task tracking
STATUSES = {"todo": "Not started", "doing": "In progress", "done": "Completed"}
PRIORITIES = {"urgent": "Urgent", "important": "Important", "medium": "Medium", "low": "Low"}
PRIORITY_COLORS = {"urgent": "#DC2626", "important": "#EA580C", "medium": "#64748B", "low": "#2563EB"}
LABEL_COLORS = ["#E11D48", "#EA580C", "#CA8A04", "#16A34A", "#0D9488", "#2563EB",
                "#7C3AED", "#DB2777", "#65A30D", "#0891B2", "#9333EA", "#78716C"]

EDGE_STYLES = {"auto": "Auto (elbow)", "hv": "Across, then down/up",
               "vh": "Down/up, then across", "straight": "Straight",
               "around_r": "Around the right side", "around_l": "Around the left side",
               "manual": "Manual (dragged by hand)"}


@dataclass
class Node:
    id: int
    kind: str = "box"            # "box" or "note"
    x: float = 0.0
    y: float = 0.0
    w: float = 200.0
    h: float = 100.0
    text: str = ""
    color: str = DEFAULT_BOX_COLOR
    font_size: int = 11
    z: float = 0.0
    in_gantt: bool = True        # boxes only; notes never appear in the Gantt
    start: date | None = None
    duration: int = 1            # working days
    progress: int = 0            # percent complete
    people: list[int] = field(default_factory=list)
    on_flow: bool = True         # False = a Gantt-only task with no box on the board
    section: int | None = None   # Gantt section id
    deadline: date | None = None  # target finish date to work towards ("Due")
    show_dates: str = "default"   # dates on this box: "default" (board setting), "show", "hide"
    row: float | None = None      # hand-set Gantt row position within its section (None = automatic)
    line: str = "solid"           # boundary border: "solid", "dashed" or "dotted"
    # Boundary outline: corners [[x, y], ...] relative to (x, y), straight
    # edges between them.  Empty = a plain (rounded) rectangle of w x h.
    outline: list = field(default_factory=list)
    align: str = "left"           # boundary title: "left", "center" or "right"
    # task tracking (Planner-style)
    status: str = "todo"          # "todo", "doing" or "done" (see STATUSES)
    done_on: date | None = None   # when it was ticked off
    priority: str = "medium"      # "urgent", "important", "medium" or "low"
    labels: list = field(default_factory=list)      # label names (colours in Settings.labels)
    checklist: list = field(default_factory=list)   # [[text, done], ...]
    notes: str = ""               # longer description, shown in the side panel
    sprint: int | None = None     # sprint id (None = backlog)

    @property
    def done(self) -> bool:
        return self.status == "done"

    @property
    def is_task(self) -> bool:
        return self.kind == "box" and self.in_gantt


@dataclass
class Edge:
    id: int
    src: int
    dst: int
    label: str = ""
    color: str = DEFAULT_EDGE_COLOR
    style: str = "auto"          # see EDGE_STYLES
    dependency: bool = True      # counts in the Gantt (False = just a drawing)
    link: str = "seq"            # "seq": target follows source; "par": may run in parallel
    lag: int = 0                 # working days; negative = overlap allowed (set by dragging)
    line: str = "auto"           # "auto" (dashed if drawing only), "solid", "dashed", "dotted"
    points: list = field(default_factory=list)   # bends [[x, y], ...] for style "manual"
    z: float = 0.0               # stacking order, shared with boxes, notes and boundaries


@dataclass
class Person:
    id: int
    name: str
    color: str


@dataclass
class Section:
    """A user-defined, collapsible group of rows in the Gantt chart."""
    id: int
    name: str
    color: str = "#64748B"
    collapsed: bool = False
    order: float = 0.0


SPRINT_STATES = {"planned": "Planned", "active": "Active", "closed": "Completed"}


@dataclass
class Sprint:
    """A time-box of work: tasks are pulled in from the backlog, worked on
    between start and end, and whatever isn't finished moves on when the
    sprint is completed."""
    id: int
    name: str
    start: date
    end: date
    goal: str = ""
    state: str = "planned"        # see SPRINT_STATES
    # filled in when the sprint is completed, so its burndown and velocity
    # can still be worked out after unfinished tasks have moved on:
    members: list = field(default_factory=list)   # task ids that were in it
    closed_on: date | None = None


def _sprint_to_dict(s: Sprint) -> dict:
    d = asdict(s)
    for k in ("start", "end", "closed_on"):
        d[k] = getattr(s, k).isoformat() if getattr(s, k) else None
    return d


def _sprint_from_dict(d: dict) -> Sprint:
    d = {k: v for k, v in d.items() if k in {f.name for f in fields(Sprint)}}
    for k in ("start", "end", "closed_on"):
        if isinstance(d.get(k), str):
            d[k] = date.fromisoformat(d[k])
    d["members"] = list(d.get("members", []))
    return Sprint(**d)


def strong_color(hex_color: str) -> str | None:
    """A deeper version of a pastel box colour, for section bars.
    Returns None for white/grey (let the section pick its own colour)."""
    try:
        r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except (ValueError, IndexError):
        return None
    h, sat, v = colorsys.rgb_to_hsv(r, g, b)
    if sat < 0.06:
        return None
    r, g, b = colorsys.hsv_to_rgb(h, max(sat, 0.6), min(v, 0.72))
    return "#%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


SECTION_COLORS = ["#2563EB", "#16A34A", "#EA580C", "#9333EA", "#DC2626",
                  "#0D9488", "#CA8A04", "#DB2777", "#4F46E5", "#64748B"]


@dataclass
class Settings:
    title: str = "Untitled board"
    skip_weekends: bool = True
    holidays: list[str] = field(default_factory=list)   # ISO dates
    auto_shift: bool = True       # push dependants later when a task moves
    show_schedule: bool = True    # show dates under box text (boxes can override)
    show_people: bool = True      # show assigned people under box text
    box_date_style: str = "range"  # "range": 1 Dec → 7 Dec   "labelled": Start 1 Dec · End 7 Dec
    target_date: str | None = None  # ISO date the whole job is working towards
    flag_overlaps: bool = True    # hatch tasks that overlap a task they follow
    snap: bool = True             # snap boxes to a 10-unit grid
    gantt_day_width: int = 24
    gantt_color_by: str = "box"   # "box" or "person"
    gantt_text_scale: float = 1.0   # Gantt text size (1.0 = 100%), for presenting
    gantt_start: str | None = None  # ISO date; None = fit the timeline to the tasks
    gantt_end: str | None = None
    labels: list = field(default_factory=list)   # [[name, colour], ...] the board's task labels
    show_ticks: bool = True       # tick boxes, priority and labels on flowchart task boxes


SCHEDULE_FIELDS = {"start", "duration", "in_gantt"}
UNDO_LIMIT = 200


def _node_to_dict(n: Node) -> dict:
    d = asdict(n)
    d["start"] = n.start.isoformat() if n.start else None
    d["deadline"] = n.deadline.isoformat() if n.deadline else None
    d["done_on"] = n.done_on.isoformat() if n.done_on else None
    return d


def _node_from_dict(d: dict) -> Node:
    d = {k: v for k, v in d.items() if k in {f.name for f in fields(Node)}}
    d["start"] = date.fromisoformat(d["start"]) if d.get("start") else None
    d["deadline"] = date.fromisoformat(d["deadline"]) if d.get("deadline") else None
    d["done_on"] = date.fromisoformat(d["done_on"]) if d.get("done_on") else None
    d["people"] = list(d.get("people", []))
    d["labels"] = list(d.get("labels", []))
    d["checklist"] = [[str(t), bool(c)] for t, c in d.get("checklist", [])]
    d["outline"] = [list(p) for p in d.get("outline", [])]
    return Node(**d)


class Project(QObject):
    node_added = Signal(int)
    node_changed = Signal(int)
    node_removed = Signal(int)
    edge_added = Signal(int)
    edge_changed = Signal(int)
    edge_removed = Signal(int)
    people_changed = Signal()
    sections_changed = Signal()
    sprints_changed = Signal()
    settings_changed = Signal()
    reset = Signal()              # everything replaced (open / undo / redo)
    changed = Signal()            # any change at all
    dirty_changed = Signal(bool)
    overlap_set = Signal(int, int, int)   # predecessor, task, working days of overlap

    def __init__(self):
        super().__init__()
        self.path: str | None = None
        self._dirty = False
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._coalesce = (None, 0.0)
        self._batch_depth = 0
        self._batch_checkpointed = False
        self.id_slot: int | None = None   # set while the board is shared (see sync.py)
        self._clear()

    # ------------------------------------------------------------------ state
    def _clear(self):
        self.nodes: dict[int, Node] = {}
        self.edges: dict[int, Edge] = {}
        self.people: dict[int, Person] = {}
        self.sections: dict[int, Section] = {}
        self.sprints: dict[int, Sprint] = {}
        self.settings = Settings()
        self._next_id = 1

    def _new_id(self) -> int:
        if getattr(self, "id_slot", None):
            # shared board: my new ids all end in my two-digit slot, so people
            # adding things at the same time never pick the same id
            i = (self._next_id // 100) * 100 + self.id_slot      # smallest free id ending in it
            if i < self._next_id:
                i += 100
            self._next_id = i + 1
            return i
        i = self._next_id
        self._next_id += 1
        return i

    @property
    def dirty(self) -> bool:
        return self._dirty

    def _set_dirty(self, value: bool):
        if value != self._dirty:
            self._dirty = value
            self.dirty_changed.emit(value)

    def _touched(self):
        self._set_dirty(True)
        self.changed.emit()

    def calendar(self) -> schedule.Calendar:
        hol = set()
        for s in self.settings.holidays:
            try:
                hol.add(date.fromisoformat(s))
            except ValueError:
                pass
        return schedule.Calendar(self.settings.skip_weekends, hol)

    # ----------------------------------------------------------- serialising
    def to_dict(self) -> dict:
        return {
            "next_id": self._next_id,
            "settings": asdict(self.settings),
            "people": [asdict(p) for p in self.people.values()],
            "sections": [asdict(s) for s in self.sections.values()],
            "sprints": [_sprint_to_dict(s) for s in self.sprints.values()],
            "nodes": [_node_to_dict(n) for n in self.nodes.values()],
            "edges": [asdict(e) for e in self.edges.values()],
        }

    def _load_dict(self, data: dict):
        self._clear()
        known = {f.name for f in fields(Settings)}
        self.settings = Settings(**{k: v for k, v in data.get("settings", {}).items() if k in known})
        for p in data.get("people", []):
            self.people[p["id"]] = Person(p["id"], p["name"], p["color"])
        known_s = {f.name for f in fields(Section)}
        for sd in data.get("sections", []):
            sec = Section(**{k: v for k, v in sd.items() if k in known_s})
            self.sections[sec.id] = sec
        for sd in data.get("sprints", []):
            sp = _sprint_from_dict(sd)
            self.sprints[sp.id] = sp
        for nd in data.get("nodes", []):
            n = _node_from_dict(nd)
            n.people = [pid for pid in n.people if pid in self.people]
            if n.section not in self.sections:
                n.section = None
            if n.sprint not in self.sprints:
                n.sprint = None
            self.nodes[n.id] = n
        known_e = {f.name for f in fields(Edge)}
        for ed in data.get("edges", []):
            e = Edge(**{k: v for k, v in ed.items() if k in known_e})
            e.points = [list(p) for p in e.points]
            if e.src in self.nodes and e.dst in self.nodes:
                self.edges[e.id] = e
        if not data.get("layered", True):
            self.restack_legacy()
        all_ids = (list(self.nodes) + list(self.edges) + list(self.people) + list(self.sections)
                   + list(self.sprints))
        self._next_id = max([data.get("next_id", 1)] + [i + 1 for i in all_ids])

    def save(self, path: str | None = None):
        path = path or self.path
        if not path:
            raise ValueError("No file name to save to.")
        storage.save(self.to_dict(), path)
        self.path = path
        self._set_dirty(False)

    def open(self, path: str):
        data = storage.load(path)
        self._load_dict(data)
        self.path = path
        self._undo.clear()
        self._redo.clear()
        self.reset.emit()
        self.changed.emit()
        self._set_dirty(False)

    def new(self):
        self._clear()
        self.path = None
        self._undo.clear()
        self._redo.clear()
        self.reset.emit()
        self.changed.emit()
        self._set_dirty(False)

    # ------------------------------------------------------------- undo/redo
    def _checkpoint(self, coalesce=None):
        """Save an undo snapshot before a change.

        `coalesce` groups rapid edits of the same thing (e.g. typing a box's
        text) into a single undo step.
        """
        if self._batch_depth:
            if self._batch_checkpointed:
                return
            self._batch_checkpointed = True
        now = time.monotonic()
        last_key, last_time = self._coalesce
        if coalesce is not None and coalesce == last_key and now - last_time < 2.0:
            self._coalesce = (coalesce, now)
            return
        self._undo.append(self.to_dict())
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self._coalesce = (coalesce, now)

    @contextmanager
    def batch(self):
        """Group several edits into one undo step:  with project.batch(): ..."""
        self._batch_depth += 1
        if self._batch_depth == 1:
            self._batch_checkpointed = False
        try:
            yield
        finally:
            self._batch_depth -= 1

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self.to_dict())
            self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self.to_dict())
            self._restore(self._redo.pop())

    def _restore(self, data):
        self._load_dict(data)
        self._coalesce = (None, 0.0)
        self.reset.emit()
        self._touched()

    # ----------------------------------------------------------------- nodes
    def add_node(self, kind="box", x=0.0, y=0.0, size="M", **values) -> Node:
        self._checkpoint()
        w, h = NOTE_SIZE if kind == "note" else BOX_SIZES.get(size, BOX_SIZES["M"])
        node = Node(id=self._new_id(), kind=kind, x=x, y=y, w=w, h=h, z=0,
                    color={"note": DEFAULT_NOTE_COLOR, "frame": DEFAULT_FRAME_COLOR}.get(
                        kind, DEFAULT_BOX_COLOR),
                    in_gantt=(kind == "box"))
        for k, v in values.items():
            setattr(node, k, v)
        if "z" not in values:
            node.z = self._new_node_z(node)
        self.nodes[node.id] = node
        self.node_added.emit(node.id)
        self._touched()
        return node

    def update_node(self, nid: int, coalesce=None, **changes):
        self.update_many({nid: changes}, coalesce)

    def update_many(self, changes: dict[int, dict], coalesce=None):
        """Apply {node_id: {field: value}} as one undo step."""
        real: dict[int, dict] = {}
        for nid, ch in changes.items():
            node = self.nodes.get(nid)
            if not node:
                continue
            ch = self._track_progress(node, {k: self._clean(k, v) for k, v in ch.items()})
            diff = {k: v for k, v in ch.items() if getattr(node, k) != v}
            if diff:
                real[nid] = diff
        if not real:
            return
        self._checkpoint(coalesce)
        schedule_touched = False
        for nid, ch in real.items():
            node = self.nodes[nid]
            for k, v in ch.items():
                setattr(node, k, v)
            schedule_touched |= bool(SCHEDULE_FIELDS & ch.keys())
            self.node_changed.emit(nid)
        for nid, ch in real.items():
            if "start" in ch:
                self._record_overlaps(nid)
        if schedule_touched:
            self._auto_shift()
        self._touched()

    @staticmethod
    def _track_progress(node: Node, ch: dict) -> dict:
        """Keep status, % complete and the done date in step:
        ticking off sets 100% and today's date; 100% means done; un-ticking
        drops back to In progress (if there was progress) or Not started."""
        ch = dict(ch)
        if "status" in ch and ch["status"] != node.status:
            st = ch["status"]
            if st == "done":
                ch.setdefault("progress", 100)
                ch.setdefault("done_on", date.today())
            else:
                ch.setdefault("done_on", None)
                prog = ch.get("progress", node.progress)
                if st == "todo":
                    ch.setdefault("progress", 0)
                elif prog >= 100:
                    ch["progress"] = 50
        elif "progress" in ch and ch["progress"] != node.progress:
            prog = ch["progress"]
            if prog >= 100:
                ch["status"] = "done"
                ch.setdefault("done_on", date.today())
            elif prog > 0:
                ch["status"] = "doing"
                ch["done_on"] = None
            elif node.status == "done":
                ch["status"] = "todo"
                ch["done_on"] = None
        return ch

    def set_done(self, node_ids, done: bool = True):
        """Tick tasks off (or un-tick them) as one undo step."""
        self.update_many({i: {"status": "done" if done else
                              ("doing" if 0 < self.nodes[i].progress < 100 else "todo")}
                          for i in node_ids if i in self.nodes})

    def label_color(self, name: str) -> str:
        for n, c in self.settings.labels:
            if n == name:
                return c
        return "#94A3B8"

    def set_labels(self, labels: list):
        """Replace the board's label list [[name, colour], ...]; tasks keep
        only labels that still exist (renames are passed as (old, new) via
        rename_label)."""
        names = {n for n, _ in labels}
        with self.batch():
            self.set_settings(labels=[list(x) for x in labels])
            self.update_many({n.id: {"labels": [l for l in n.labels if l in names]}
                              for n in self.nodes.values() if set(n.labels) - names})

    def rename_label(self, old: str, new: str):
        new = new.strip()
        if not new or old == new:
            return
        with self.batch():
            self.set_settings(labels=[[new if n == old else n, c] for n, c in self.settings.labels])
            self.update_many({n.id: {"labels": [new if l == old else l for l in n.labels]}
                              for n in self.nodes.values() if old in n.labels})

    def add_label(self, name: str, color: str | None = None) -> str:
        name = name.strip()
        if name and name not in {n for n, _ in self.settings.labels}:
            used = {c for _, c in self.settings.labels}
            color = color or next((c for c in LABEL_COLORS if c not in used),
                                  LABEL_COLORS[len(self.settings.labels) % len(LABEL_COLORS)])
            self.set_settings(labels=self.settings.labels + [[name, color]])
        return name

    @staticmethod
    def _clean(key, value):
        if key == "duration":
            return max(1, int(value))
        if key == "progress":
            return max(0, min(100, int(value)))
        if key == "w":
            return max(MIN_W, float(value))
        if key == "h":
            return max(MIN_H, float(value))
        if key == "people":
            return sorted(set(value))
        if key == "outline":
            return [[float(x), float(y)] for x, y in value]
        if key == "status":
            return value if value in STATUSES else "todo"
        if key == "priority":
            return value if value in PRIORITIES else "medium"
        if key == "labels":
            return list(dict.fromkeys(str(v) for v in value))      # unique, keep order
        if key == "checklist":
            return [[str(t), bool(c)] for t, c in value]
        return value

    def delete(self, node_ids=(), edge_ids=()):
        node_ids = {i for i in node_ids if i in self.nodes}
        edge_ids = {i for i in edge_ids if i in self.edges}
        edge_ids |= {e.id for e in self.edges.values()
                     if e.src in node_ids or e.dst in node_ids}
        if not node_ids and not edge_ids:
            return
        self._checkpoint()
        for eid in edge_ids:
            del self.edges[eid]
            self.edge_removed.emit(eid)
        for nid in node_ids:
            del self.nodes[nid]
            self.node_removed.emit(nid)
        self._touched()

    # ------------------------------------------------------------- stacking
    # Boxes, notes, boundaries and arrows share one stacking order (z): a
    # higher z is drawn in front.  New things get sensible defaults:
    #   boxes / notes  in front of everything
    #   arrows         just behind the lowest box (so they run under boxes)
    #   boundaries     behind everything, or just in front of a boundary
    #                  they sit inside (so nested ones stay visible)
    # Equal z values are allowed (all arrows start level, for instance).

    def _all_z(self) -> list[float]:
        return [n.z for n in self.nodes.values()] + [e.z for e in self.edges.values()]

    def _new_node_z(self, node: Node) -> float:
        zs = self._all_z()
        if node.kind != "frame":
            return max(zs, default=0) + 1
        inside = [f.z for f in self.nodes.values() if f.kind == "frame"
                  and f.x <= node.x and f.y <= node.y
                  and f.x + f.w >= node.x + node.w and f.y + f.h >= node.y + node.h]
        if inside:
            return max(inside) + 0.5
        return min(zs, default=0) - 1

    def _new_edge_z(self) -> float:
        lowest_box = min((n.z for n in self.nodes.values() if n.kind != "frame"),
                         default=float("inf"))
        under = [e.z for e in self.edges.values() if e.z < lowest_box]
        if under:
            return max(under)                  # level with the arrows already under the boxes
        return 0.0 if lowest_box == float("inf") else lowest_box - 0.5

    def set_layers(self, node_z: dict[int, float], edge_z: dict[int, float]):
        """Apply new stacking values as one undo step, then renumber everything
        1, 2, 3... (keeping ties) so the numbers stay small and tidy."""
        node_z = {k: v for k, v in node_z.items() if k in self.nodes}
        edge_z = {k: v for k, v in edge_z.items() if k in self.edges}
        if not node_z and not edge_z:
            return
        self._checkpoint()
        for k, v in node_z.items():
            self.nodes[k].z = v
        for k, v in edge_z.items():
            self.edges[k].z = v
        rank = {z: i + 1 for i, z in enumerate(sorted(set(self._all_z())))}
        for n in self.nodes.values():
            old, n.z = n.z, float(rank[n.z])
            if n.id in node_z or old != n.z:
                self.node_changed.emit(n.id)
        for e in self.edges.values():
            old, e.z = e.z, float(rank[e.z])
            if e.id in edge_z or old != e.z:
                self.edge_changed.emit(e.id)
        self._touched()

    def restack_legacy(self):
        """Files from before stacking was shared (format 8 and older) drew
        boundaries behind arrows, biggest at the bottom, and arrows behind
        boxes.  Turn that into explicit z values so they look the same."""
        frames = sorted((n for n in self.nodes.values() if n.kind == "frame"),
                        key=lambda n: (-(n.w * n.h), n.id))
        others = sorted((n for n in self.nodes.values() if n.kind != "frame"),
                        key=lambda n: (n.z, n.id))
        z = 1.0
        for n in frames:
            n.z, z = z, z + 1
        for e in self.edges.values():
            e.z = z                            # arrows all level, as before
        z += 1
        for n in others:
            n.z, z = z, z + 1

    def bring_to_front(self, node_ids, front=True, edge_ids=()):
        """Move things to the very front (or very back), keeping their own order."""
        node_ids, edge_ids = list(node_ids), list(edge_ids)
        if not node_ids and not edge_ids:
            return
        zs = self._all_z() or [0]
        things = sorted([(self.nodes[i].z, "n", i) for i in node_ids]
                        + [(self.edges[i].z, "e", i) for i in edge_ids])
        base = max(zs) + 1 if front else min(zs) - len(things)
        nz, ez = {}, {}
        for k, (_, kind, i) in enumerate(things):
            (nz if kind == "n" else ez)[i] = base + k
        self.set_layers(nz, ez)

    # ----------------------------------------------------------------- edges
    def add_edge(self, src: int, dst: int, **values) -> Edge | None:
        """Add an arrow src -> dst.  Returns None for self-links and duplicates."""
        if src == dst or src not in self.nodes or dst not in self.nodes:
            return None
        if "frame" in (self.nodes[src].kind, self.nodes[dst].kind):
            return None                      # boundaries aren't linked with arrows
        if any(e.src == src and e.dst == dst for e in self.edges.values()):
            return None
        self._checkpoint()
        edge = Edge(id=self._new_id(), src=src, dst=dst, **values)
        if "z" not in values:
            edge.z = self._new_edge_z()
        self.edges[edge.id] = edge
        self.edge_added.emit(edge.id)
        self._auto_shift()
        self._touched()
        return edge

    def update_edge(self, eid: int, coalesce=None, **changes):
        edge = self.edges.get(eid)
        if not edge:
            return
        diff = {k: v for k, v in changes.items() if getattr(edge, k) != v}
        if not diff:
            return
        self._checkpoint(coalesce)
        for k, v in diff.items():
            setattr(edge, k, v)
        self.edge_changed.emit(eid)
        if {"src", "dst", "dependency", "link", "lag"} & diff.keys():
            self._auto_shift()
        self._touched()

    def reverse_edge(self, eid: int):
        e = self.edges.get(eid)
        if e and not any(o.src == e.dst and o.dst == e.src for o in self.edges.values()):
            self.update_edge(eid, src=e.dst, dst=e.src)

    # ---------------------------------------------------------------- people
    def add_person(self, name: str, color: str | None = None) -> Person:
        self._checkpoint()
        color = color or PEOPLE_COLORS[len(self.people) % len(PEOPLE_COLORS)]
        p = Person(self._new_id(), name.strip() or "New person", color)
        self.people[p.id] = p
        self.people_changed.emit()
        self._touched()
        return p

    def update_person(self, pid: int, **changes):
        p = self.people.get(pid)
        if not p:
            return
        diff = {k: v for k, v in changes.items() if getattr(p, k) != v}
        if not diff:
            return
        self._checkpoint(("person", pid))
        for k, v in diff.items():
            setattr(p, k, v)
        self.people_changed.emit()
        self._touched()

    def delete_person(self, pid: int):
        if pid not in self.people:
            return
        self._checkpoint()
        del self.people[pid]
        for n in self.nodes.values():
            if pid in n.people:
                n.people.remove(pid)
                self.node_changed.emit(n.id)
        self.people_changed.emit()
        self._touched()

    # -------------------------------------------------------------- sections
    def ordered_sections(self) -> list[Section]:
        return sorted(self.sections.values(), key=lambda s: (s.order, s.id))

    def add_section(self, name: str, color: str | None = None, node_ids=()) -> Section:
        self._checkpoint()
        color = color or SECTION_COLORS[len(self.sections) % len(SECTION_COLORS)]
        order = max([s.order for s in self.sections.values()], default=0) + 1
        sec = Section(self._new_id(), name.strip() or "New section", color, False, order)
        self.sections[sec.id] = sec
        for nid in node_ids:
            if nid in self.nodes:
                self.nodes[nid].section = sec.id
                self.node_changed.emit(nid)
        self.sections_changed.emit()
        self._touched()
        return sec

    def update_section(self, sid: int, undoable=True, **changes):
        sec = self.sections.get(sid)
        if not sec:
            return
        diff = {k: v for k, v in changes.items() if getattr(sec, k) != v}
        if not diff:
            return
        if undoable:
            self._checkpoint(("section", sid))
        for k, v in diff.items():
            setattr(sec, k, v)
        self.sections_changed.emit()
        self._touched()

    def delete_section(self, sid: int):
        """Remove a section; its tasks stay, just ungrouped."""
        if sid not in self.sections:
            return
        self._checkpoint()
        del self.sections[sid]
        for n in self.nodes.values():
            if n.section == sid:
                n.section = None
                self.node_changed.emit(n.id)
        self.sections_changed.emit()
        self._touched()

    # ------------------------------------------------------------- sprints
    def ordered_sprints(self, include_closed=True) -> list[Sprint]:
        return sorted((s for s in self.sprints.values() if include_closed or s.state != "closed"),
                      key=lambda s: (s.start, s.id))

    def active_sprint(self) -> Sprint | None:
        act = [s for s in self.ordered_sprints() if s.state == "active"]
        return act[0] if act else None

    def add_sprint(self, name: str | None = None, start: date | None = None,
                   weeks: int = 2, goal: str = "") -> Sprint:
        """A new sprint, by default starting the Monday after the last one
        ends (or this Monday) and running `weeks` weeks to a Friday."""
        from datetime import timedelta
        last = max((s.end for s in self.sprints.values()), default=None)
        if start is None:
            if last is None:                        # first sprint: this week's Monday
                start = date.today() - timedelta(days=date.today().weekday())
            else:                                   # the first Monday after the last sprint
                base = last + timedelta(days=1)
                start = base + timedelta(days=(7 - base.weekday()) % 7)
        end = start + timedelta(days=7 * max(1, weeks) - 3)       # Friday of the last week
        self._checkpoint()
        sp = Sprint(self._new_id(), (name or f"Sprint {len(self.sprints) + 1}").strip(),
                    start, max(start, end), goal)
        self.sprints[sp.id] = sp
        self.sprints_changed.emit()
        self._touched()
        return sp

    def update_sprint(self, sid: int, undoable=True, **changes):
        sp = self.sprints.get(sid)
        if not sp:
            return
        if "state" in changes and changes["state"] not in SPRINT_STATES:
            changes.pop("state")
        diff = {k: v for k, v in changes.items() if getattr(sp, k) != v}
        if not diff:
            return
        if undoable:
            self._checkpoint(("sprint", sid))
        for k, v in diff.items():
            setattr(sp, k, v)
        if sp.end < sp.start:
            sp.end = sp.start
        self.sprints_changed.emit()
        self._touched()

    def delete_sprint(self, sid: int):
        """Remove a sprint; its tasks go back to the backlog."""
        if sid not in self.sprints:
            return
        self._checkpoint()
        del self.sprints[sid]
        for n in self.nodes.values():
            if n.sprint == sid:
                n.sprint = None
                self.node_changed.emit(n.id)
        self.sprints_changed.emit()
        self._touched()

    def sprint_tasks(self, sid: int) -> list[int]:
        """Tasks in a sprint: those assigned to it now, plus (for a completed
        sprint) those that were in it when it was completed."""
        sp = self.sprints.get(sid)
        now = [n.id for n in self.nodes.values() if n.is_task and n.sprint == sid]
        if sp and sp.state == "closed":
            now += [i for i in sp.members if i in self.nodes and i not in now]
        return now

    def start_sprint(self, sid: int):
        """Make this the active sprint (only one at a time)."""
        with self.batch():
            for s in self.sprints.values():
                if s.state == "active" and s.id != sid:
                    self.update_sprint(s.id, state="planned")
            self.update_sprint(sid, state="active")

    def complete_sprint(self, sid: int, move_to: int | None = None) -> list[int]:
        """Close a sprint.  Unfinished tasks move to `move_to` (another sprint,
        or None for the backlog).  Returns the ids that moved."""
        sp = self.sprints.get(sid)
        if not sp:
            return []
        tasks = self.sprint_tasks(sid)
        unfinished = [i for i in tasks if not self.nodes[i].done]
        with self.batch():
            self.update_sprint(sid, state="closed", members=list(tasks), closed_on=date.today())
            if move_to == sid:
                move_to = None
            self.update_many({i: {"sprint": move_to} for i in unfinished})
        return unfinished

    def sprint_done(self, sid: int) -> list[int]:
        """Tasks finished in the sprint (for a completed sprint: finished by the
        day it was completed, not later in another sprint)."""
        sp = self.sprints.get(sid)
        out = []
        for i in self.sprint_tasks(sid):
            n = self.nodes[i]
            if n.done and not (sp and sp.state == "closed" and sp.closed_on and n.done_on
                               and n.done_on > sp.closed_on):
                out.append(i)
        return out

    def task_effort(self, nid: int, measure: str = "days") -> float:
        """How much work a task counts for: its working days, or 1 per task."""
        return 1.0 if measure == "tasks" else float(max(1, self.nodes[nid].duration))

    def burndown(self, sid: int, measure: str = "days", today: date | None = None):
        """[(day, remaining or None for the future, ideal)] for each day of the
        sprint.  Work is done on the day a task was ticked off (done_on)."""
        from datetime import timedelta
        sp = self.sprints[sid]
        today = today or date.today()
        tasks = self.sprint_tasks(sid)
        total = sum(self.task_effort(i, measure) for i in tasks)
        cal = self.calendar()
        days = [sp.start + timedelta(days=k) for k in range((sp.end - sp.start).days + 1)]
        work = [d for d in days if cal.is_workday(d)] or days
        out = []
        for d in days:
            k = sum(1 for w in work if w <= d)            # working days elapsed by end of d
            ideal = total * max(0.0, 1 - k / len(work))
            if d > today and sp.state != "closed":
                out.append((d, None, ideal))
                continue
            done = sum(self.task_effort(i, measure) for i in tasks
                       if self.nodes[i].done and self.nodes[i].done_on and self.nodes[i].done_on <= d)
            out.append((d, total - done, ideal))
        return out

    def velocity(self, measure: str = "days") -> list[tuple[str, float, float]]:
        """[(sprint name, committed, completed)] for completed sprints, oldest first."""
        out = []
        for sp in self.ordered_sprints():
            if sp.state != "closed":
                continue
            tasks = self.sprint_tasks(sp.id)
            committed = sum(self.task_effort(i, measure) for i in tasks)
            done = sum(self.task_effort(i, measure) for i in self.sprint_done(sp.id))
            out.append((sp.name, committed, done))
        return out

    def move_section(self, sid: int, delta: int):
        order = self.ordered_sections()
        ids = [s.id for s in order]
        if sid not in ids:
            return
        i = ids.index(sid)
        j = max(0, min(len(ids) - 1, i + delta))
        if i == j:
            return
        self._checkpoint()
        ids.insert(j, ids.pop(i))
        for k, s_id in enumerate(ids):
            self.sections[s_id].order = k + 1
        self.sections_changed.emit()
        self._touched()

    def set_all_collapsed(self, collapsed: bool):
        for s in self.sections.values():
            s.collapsed = collapsed
        self.sections_changed.emit()
        self._touched()

    def sections_from_headings(self, heading_ids: list[int]) -> int:
        """Turn heading boxes on the flowchart into Gantt sections.

        Each heading becomes a section (its text and colour), and every box
        reachable downstream from it along arrows - without passing through
        another heading - is put in that section.  The heading boxes
        themselves are taken out of the Gantt (the section row replaces them).
        Returns how many boxes were assigned.
        """
        heads = [h for h in heading_ids if h in self.nodes]
        if not heads:
            return 0
        heads.sort(key=lambda i: (self.nodes[i].x, self.nodes[i].y))
        out: dict[int, list[int]] = {}
        for e in self.edges.values():
            out.setdefault(e.src, []).append(e.dst)
        assigned = 0
        with self.batch():
            claimed: set[int] = set(heads)
            for h in heads:
                hn = self.nodes[h]
                name = " ".join(hn.text.split()) or "Section"
                color = strong_color(hn.color)
                sec = self.add_section(name[:60], color)
                stack, members = list(out.get(h, [])), []
                while stack:
                    n = stack.pop()
                    if n in claimed or n not in self.nodes:
                        continue
                    claimed.add(n)
                    if self.nodes[n].kind == "box":
                        members.append(n)
                    stack.extend(out.get(n, []))
                changes = {m: {"section": sec.id} for m in members}
                changes[h] = {"in_gantt": False}
                self.update_many(changes)
                assigned += len(members)
        return assigned

    # ------------------------------------------------- Gantt-only tasks
    def add_task(self, text="New task", section=None, start=None, duration=1) -> Node:
        """A task that lives only in the Gantt chart (no box on the board)."""
        return self.add_node("box", 0, 0, "M", text=text, on_flow=False, section=section,
                             start=start, duration=duration)

    def set_on_flow(self, positions: dict[int, tuple[float, float]], colors=None):
        """Put Gantt-only tasks on the flowchart at the given positions."""
        changes = {}
        for nid, (x, y) in positions.items():
            ch = {"on_flow": True, "x": x, "y": y}
            if colors and nid in colors:
                ch["color"] = colors[nid]
            changes[nid] = ch
        self.update_many(changes)

    def person_names(self, ids) -> list[str]:
        return [self.people[i].name for i in ids if i in self.people]

    # -------------------------------------------------------------- settings
    def set_settings(self, undoable=True, **changes):
        diff = {k: v for k, v in changes.items() if getattr(self.settings, k) != v}
        if not diff:
            return
        if undoable:
            self._checkpoint()
        for k, v in diff.items():
            setattr(self.settings, k, v)
        self.settings_changed.emit()
        if {"skip_weekends", "holidays", "auto_shift"} & diff.keys():
            self._auto_shift()
        self._touched()

    # -------------------------------------------------------------- schedule
    def task_ids(self) -> list[int]:
        return [n.id for n in self.nodes.values() if n.is_task]

    def dependencies(self) -> list[tuple[int, int]]:
        """Task -> task dependencies derived from the arrows."""
        arrows = [(e.src, e.dst) for e in self.edges.values() if e.dependency]
        return schedule.task_dependencies(self.task_ids(), arrows)

    def _position_key(self, nid):
        n = self.nodes[nid]
        return (n.y, n.x, nid)

    def task_order(self) -> tuple[list[int], list[tuple[int, int]]]:
        """Gantt row order (predecessors first, then top-to-bottom) and any
        arrows ignored because they form a loop."""
        return schedule.topo_order(self.task_ids(), self.dependencies(), self._position_key)

    def gantt_groups(self) -> dict:
        """{section_id or None: [task ids in Gantt row order]}.

        Within a group, rows follow the links (predecessors first).  Once you
        shuffle rows by hand, the hand-set positions win; tasks added later
        go to the bottom of their group until you move them."""
        order, _ = self.task_order()
        rank = {t: k for k, t in enumerate(order)}
        groups: dict = {None: []}
        for s in self.ordered_sections():
            groups[s.id] = []
        for t in order:
            groups.setdefault(self.nodes[t].section, []).append(t)
        for key, ids in groups.items():
            if any(self.nodes[t].row is not None for t in ids):
                ids.sort(key=lambda t: (self.nodes[t].row is None,
                                        self.nodes[t].row or 0.0, rank[t]))
        return groups

    def place_tasks(self, ids: list[int], section, before: int | None):
        """Move tasks to `section`, just above task `before` (None = bottom).
        Every task in that section gets a hand-set row position, so the
        order sticks.  One undo step."""
        ids = [i for i in ids if i in self.nodes]
        if not ids:
            return
        groups = self.gantt_groups()
        moving = set(ids)
        # keep the moved tasks in their current on-screen order
        flat = [t for g in groups.values() for t in g]
        ids = sorted(ids, key=lambda t: flat.index(t) if t in flat else 1e9)
        target = [t for t in groups.get(section, []) if t not in moving]
        pos = target.index(before) if before in target else len(target)
        target[pos:pos] = ids
        changes = {t: {"row": float(k + 1)} for k, t in enumerate(target)}
        for t in ids:
            changes[t]["section"] = section
        self.update_many(changes)

    def reset_row_order(self, section=...):
        """Back to automatic order (by links) for one section, or all."""
        self.update_many({n.id: {"row": None} for n in self.nodes.values()
                          if n.row is not None and (section is ... or n.section == section)})

    def _record_overlaps(self, nid: int):
        """The user has just set this task's start.  If that makes it overlap
        a task it follows, keep the overlap (so auto-shift won't push it back)
        and flag it.  Starting after the predecessor clears the overlap."""
        n = self.nodes.get(nid)
        if not (n and n.is_task and n.start):
            return
        cal = self.calendar()
        for e in self.edges.values():
            if e.dst != nid or not e.dependency or e.link != "seq":
                continue
            src = self.nodes.get(e.src)
            if not (src and src.is_task and src.start):
                continue
            ov = cal.overlap_days(src.start, src.duration, n.start)
            lag = -ov if ov else (0 if e.lag < 0 else e.lag)
            if lag != e.lag:
                e.lag = lag
                self.edge_changed.emit(e.id)
                if ov:
                    self.overlap_set.emit(e.src, nid, ov)

    def remove_overlap(self, node_ids) -> int:
        """Make these tasks start after the tasks they follow again."""
        ids = set(node_ids)
        cal = self.calendar()
        with self.batch():
            edges = [e for e in self.edges.values()
                     if e.dst in ids and e.dependency and e.link == "seq" and e.lag < 0]
            for e in edges:
                self.update_edge(e.id, lag=0)
            moves = {}
            for (s, d), _ov in self.overlaps().items():
                if d in ids:
                    a = self.nodes[s]
                    start = cal.day_after(cal.end_date(a.start, a.duration))
                    moves[d] = max(start, moves.get(d, start))
            if moves:
                self.update_many({d: {"start": st} for d, st in moves.items()})
        return len(edges) + len(moves)

    def link_edges(self, src: int, dst: int) -> list[int]:
        """The arrows that make the Gantt link src -> dst: the direct arrow,
        or - if the link runs through boxes/notes that aren't in the Gantt -
        the arrows into dst on that route."""
        direct = [e.id for e in self.edges.values() if e.src == src and e.dst == dst]
        if direct:
            return direct
        tasks = set(self.task_ids())
        out: dict = {}
        for e in self.edges.values():
            out.setdefault(e.src, []).append(e)
        found, stack, seen = [], [src], set()
        while stack:
            n = stack.pop()
            for e in out.get(n, []):
                if e.dst == dst and n != src:
                    found.append(e.id)
                elif e.dst not in tasks and e.dst not in seen:
                    seen.add(e.dst)
                    stack.append(e.dst)
        return found

    def delete_link(self, src: int, dst: int) -> int:
        """Remove the Gantt link src -> dst (and so its arrow on the flowchart)."""
        ids = self.link_edges(src, dst)
        if ids:
            self.delete(edge_ids=ids)
        return len(ids)

    def set_link_kind(self, src: int, dst: int, kind: str):
        """'seq' (follows), 'par' (may run in parallel) for the arrow src -> dst."""
        for e in self.edges.values():
            if e.src == src and e.dst == dst:
                self.update_edge(e.id, link=kind, lag=0 if kind == "par" else e.lag, dependency=True)

    def constraints(self) -> list[tuple[int, int, int]]:
        """Date rules between tasks: (predecessor, task, lag).  Only
        sequential links count; parallel links just show the flow."""
        seq = [e for e in self.edges.values() if e.dependency and e.link == "seq"]
        pairs = schedule.task_dependencies(self.task_ids(), [(e.src, e.dst) for e in seq])
        direct = {(e.src, e.dst): e.lag for e in seq}
        return [(a, b, direct.get((a, b), 0)) for a, b in pairs]

    def parallel_links(self) -> set[tuple[int, int]]:
        tasks = set(self.task_ids())
        return {(e.src, e.dst) for e in self.edges.values()
                if e.dependency and e.link == "par" and e.src in tasks and e.dst in tasks}

    def overlaps(self) -> dict:
        """{(predecessor, task): working days of overlap} for sequential links
        where the task starts before its predecessor has finished."""
        cal = self.calendar()
        out = {}
        for s, d, _lag in self.constraints():
            a, b = self.nodes[s], self.nodes[d]
            if a.start and b.start:
                ov = cal.overlap_days(a.start, a.duration, b.start)
                if ov:
                    out[(s, d)] = ov
        return out

    def _task_table(self):
        return {i: (self.nodes[i].start, self.nodes[i].duration) for i in self.task_ids()}

    def _auto_shift(self):
        """If 'keep dependants after predecessors' is on, push tasks later."""
        if not self.settings.auto_shift:
            return
        changes = schedule.auto_schedule(self._task_table(), self.constraints(),
                                         self.calendar(), date.today(),
                                         self._position_key, fill_unscheduled=False)
        for nid, start in changes.items():
            self.nodes[nid].start = start
            self.node_changed.emit(nid)

    def auto_schedule(self, default_start: date | None = None) -> int:
        """Schedule every task from the arrows (the Gantt 'Auto-schedule'
        button).  Returns how many tasks changed."""
        starts = [s for s, _ in self._task_table().values() if s]
        default_start = default_start or (min(starts) if starts else date.today())
        changes = schedule.auto_schedule(self._task_table(), self.constraints(),
                                         self.calendar(), default_start,
                                         self._position_key, fill_unscheduled=True)
        if changes:
            self.update_many({nid: {"start": s} for nid, s in changes.items()})
        return len(changes)

    def conflicts(self) -> set[tuple[int, int]]:
        return set(self.overlaps())

    def end_date(self, nid: int) -> date | None:
        n = self.nodes[nid]
        return self.calendar().end_date(n.start, n.duration) if n.start else None

    # ------------------------------------------------------- due dates
    def target_date(self) -> date | None:
        try:
            return date.fromisoformat(self.settings.target_date) if self.settings.target_date else None
        except ValueError:
            return None

    def slack(self, nid: int) -> int | None:
        """Working days to spare before the task's due date (negative = late).
        None if the task has no due date or isn't scheduled."""
        n = self.nodes[nid]
        end = self.end_date(nid)
        if not (n.deadline and end):
            return None
        cal = self.calendar()
        if end <= n.deadline:
            return cal.workdays_after(end, n.deadline)
        return -cal.workdays_after(n.deadline, end)

    def late_tasks(self) -> list[int]:
        return [i for i in self.task_ids() if (self.slack(i) or 0) < 0]

    def past_target(self) -> list[int]:
        """Tasks that finish after the board's overall target date."""
        t = self.target_date()
        return [i for i in self.task_ids() if t and self.end_date(i) and self.end_date(i) > t] if t else []

    def schedule_to_due(self, node_ids) -> int:
        """Plan backwards: start each task so it finishes on its due date."""
        cal = self.calendar()
        changes = {i: {"start": cal.start_for_end(self.nodes[i].deadline, self.nodes[i].duration)}
                   for i in node_ids if i in self.nodes and self.nodes[i].deadline}
        self.update_many(changes)
        return len(changes)
