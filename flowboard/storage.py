"""Save and load boards as SQLite files (*.flow).

The .flow file is an ordinary SQLite database, so it can be opened with any
SQLite tool (e.g. "DB Browser for SQLite") or queried from Python:

    meta(key, value)                      board settings, stored as JSON text
    people(id, name, color)
    nodes(id, kind, x, y, w, h, text, color, font_size, z,
          in_gantt, start_date, duration, progress, on_flow, section_id,
          deadline, show_dates, gantt_row, line, outline, align,
          status, done_on, priority, labels, checklist, notes, sprint_id)
    sections(id, name, color, collapsed, sort_order)   Gantt sections
    sprints(id, name, start_date, end_date, goal, state, members, closed_on)
    node_people(node_id, person_id)       who is assigned to which box
    edges(id, src, dst, label, color, style, dependency, points, link, lag)

Saving is crash-safe: the board is written to a temporary file first, the
previous version is kept as <name>.flow.bak, and only then is the temporary
file renamed over the real one.  A half-written file can never replace a
good one.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3

SCHEMA_VERSION = 11  # 2: sections, Gantt-only tasks; 3: due dates; 4: hand-routed arrows; 5: row order;
                     # 6: parallel links and overlaps; 7: boundaries and line styles;
                     # 8: custom boundary outlines; 9: arrows join the stacking order,
                     #    boundary title position; 10: task tracking (status, priority,
                     #    labels, checklist, notes); 11: sprints

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL
);
CREATE TABLE nodes (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,            -- 'box', 'note' or 'frame' (boundary)
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL,
    font_size INTEGER NOT NULL DEFAULT 11,
    z REAL NOT NULL DEFAULT 0,
    in_gantt INTEGER NOT NULL DEFAULT 1,
    start_date TEXT,               -- ISO date 'YYYY-MM-DD' or NULL
    duration INTEGER NOT NULL DEFAULT 1,   -- working days
    progress INTEGER NOT NULL DEFAULT 0,   -- percent
    on_flow INTEGER NOT NULL DEFAULT 1,    -- 0 = Gantt-only task, not drawn on the board
    section_id INTEGER REFERENCES sections(id) ON DELETE SET NULL,
    deadline TEXT,                          -- ISO date the task should finish by, or NULL
    show_dates TEXT NOT NULL DEFAULT 'default', -- dates on the box: default / show / hide
    gantt_row REAL,                         -- hand-set Gantt row position, NULL = automatic
    line TEXT NOT NULL DEFAULT 'solid',     -- boundary border style
    outline TEXT NOT NULL DEFAULT '[]',     -- JSON corners of a custom boundary shape
    align TEXT NOT NULL DEFAULT 'left',     -- boundary title: 'left', 'center' or 'right'
    status TEXT NOT NULL DEFAULT 'todo',    -- 'todo', 'doing' or 'done'
    done_on TEXT,                           -- ISO date it was ticked off, or NULL
    priority TEXT NOT NULL DEFAULT 'medium',-- 'urgent', 'important', 'medium' or 'low'
    labels TEXT NOT NULL DEFAULT '[]',      -- JSON list of label names
    checklist TEXT NOT NULL DEFAULT '[]',   -- JSON [[text, done], ...]
    notes TEXT NOT NULL DEFAULT '',         -- longer description
    sprint_id INTEGER REFERENCES sprints(id) ON DELETE SET NULL   -- NULL = backlog
);
CREATE TABLE sprints (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT NOT NULL,               -- ISO dates, inclusive
    end_date TEXT NOT NULL,
    goal TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'planned',  -- 'planned', 'active' or 'closed'
    members TEXT NOT NULL DEFAULT '[]',     -- JSON task ids, recorded when completed
    closed_on TEXT                          -- ISO date it was completed, or NULL
);
CREATE TABLE sections (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL,
    collapsed INTEGER NOT NULL DEFAULT 0,
    sort_order REAL NOT NULL DEFAULT 0
);
CREATE TABLE node_people (
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    PRIMARY KEY (node_id, person_id)
);
CREATE TABLE edges (
    id INTEGER PRIMARY KEY,
    src INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    dst INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL,
    style TEXT NOT NULL DEFAULT 'auto',
    dependency INTEGER NOT NULL DEFAULT 1,
    points TEXT NOT NULL DEFAULT '[]',     -- JSON bend points of a hand-routed arrow
    link TEXT NOT NULL DEFAULT 'seq',      -- 'seq' = target follows source, 'par' = may run in parallel
    lag INTEGER NOT NULL DEFAULT 0,        -- working days; negative = allowed overlap
    line TEXT NOT NULL DEFAULT 'auto',     -- 'auto', 'solid', 'dashed' or 'dotted'
    z REAL NOT NULL DEFAULT 0              -- stacking order, shared with the nodes
);
"""

NODE_COLS = ["id", "kind", "x", "y", "w", "h", "text", "color", "font_size", "z",
             "in_gantt", "start", "duration", "progress", "on_flow", "section",
             "deadline", "show_dates", "row", "line", "outline", "align",
             "status", "done_on", "priority", "labels", "checklist", "notes", "sprint"]
JSON_COLS = {"outline", "labels", "checklist"}      # stored as JSON text
BOOL_COLS = {"in_gantt", "on_flow"}
EDGE_COLS = ["id", "src", "dst", "label", "color", "style", "dependency", "points", "link", "lag",
             "line", "z"]


def save(data: dict, path: str) -> None:
    """Write a project dict (from Project.to_dict) to `path` atomically."""
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        meta = {"schema_version": SCHEMA_VERSION, "next_id": data["next_id"],
                **{f"setting.{k}": v for k, v in data["settings"].items()}}
        con.executemany("INSERT INTO meta VALUES (?, ?)",
                        [(k, json.dumps(v)) for k, v in meta.items()])
        con.executemany("INSERT INTO people VALUES (?, ?, ?)",
                        [(p["id"], p["name"], p["color"]) for p in data["people"]])
        con.executemany("INSERT INTO sprints VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(s["id"], s["name"], s["start"], s["end"], s.get("goal", ""),
                          s.get("state", "planned"), json.dumps(s.get("members", [])),
                          s.get("closed_on")) for s in data.get("sprints", [])])
        con.executemany("INSERT INTO sections VALUES (?, ?, ?, ?, ?)",
                        [(s["id"], s["name"], s["color"], int(s["collapsed"]), s["order"])
                         for s in data.get("sections", [])])
        for n in data["nodes"]:
            con.execute(f"INSERT INTO nodes VALUES ({','.join('?' * len(NODE_COLS))})",
                        [int(n[c]) if c in BOOL_COLS else json.dumps(n[c]) if c in JSON_COLS
                         else n[c] for c in NODE_COLS])
            con.executemany("INSERT INTO node_people VALUES (?, ?)",
                            [(n["id"], pid) for pid in n["people"]])
        con.executemany(f"INSERT INTO edges VALUES ({','.join('?' * len(EDGE_COLS))})",
                        [[int(e[c]) if c == "dependency" else json.dumps(e[c]) if c == "points"
                          else e[c] for c in EDGE_COLS]
                         for e in data["edges"]])
        con.commit()
    finally:
        con.close()

    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")   # keep the previous version
    os.replace(tmp, path)                  # atomic on Windows, macOS and Linux


def load(path: str) -> dict:
    """Read a .flow file back into a project dict."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        meta = {r["key"]: json.loads(r["value"]) for r in con.execute("SELECT * FROM meta")}
        version = meta.get("schema_version", 1)
        if version > SCHEMA_VERSION:
            raise ValueError(f"{path} was saved by a newer version of Flowboard "
                             f"(file format {version}).")
        settings = {k[len("setting."):]: v for k, v in meta.items() if k.startswith("setting.")}
        people = [dict(r) for r in con.execute("SELECT * FROM people ORDER BY id")]
        assign: dict[int, list[int]] = {}
        for r in con.execute("SELECT * FROM node_people ORDER BY person_id"):
            assign.setdefault(r["node_id"], []).append(r["person_id"])
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        sections = []
        if "sections" in tables:
            sections = [{"id": r["id"], "name": r["name"], "color": r["color"],
                         "collapsed": bool(r["collapsed"]), "order": r["sort_order"]}
                        for r in con.execute("SELECT * FROM sections")]
        sprints = []
        if "sprints" in tables:
            sprints = [{"id": r["id"], "name": r["name"], "start": r["start_date"],
                        "end": r["end_date"], "goal": r["goal"], "state": r["state"],
                        "members": json.loads(r["members"] or "[]"), "closed_on": r["closed_on"]}
                       for r in con.execute("SELECT * FROM sprints")]
        nodes = []
        for r in con.execute("SELECT * FROM nodes ORDER BY z, id"):
            n = dict(r)
            n["start"] = n.pop("start_date")
            n["in_gantt"] = bool(n["in_gantt"])
            n["on_flow"] = bool(n.get("on_flow", 1))      # missing in version 1 files
            n["section"] = n.pop("section_id", None)
            n["sprint"] = n.pop("sprint_id", None)          # missing before version 11
            n.setdefault("deadline", None)                 # missing before version 3
            n.setdefault("show_dates", "default")
            n["row"] = n.pop("gantt_row", None)            # missing before version 5
            n.setdefault("line", "solid")                  # missing before version 7
            for c in JSON_COLS:                            # outline: version 8, rest: 10
                n[c] = json.loads(n.get(c) or "[]")
            n.setdefault("align", "left")                  # missing before version 9
            # status, done_on, priority, notes: missing before version 10; the
            # model fills in defaults (and treats 100% done as Completed)
            if "status" not in n and n.get("progress", 0) >= 100:
                n["status"] = "done"
            n["people"] = assign.get(n["id"], [])
            nodes.append(n)
        edges = []
        for r in con.execute("SELECT * FROM edges ORDER BY id"):
            e = dict(r)
            e["dependency"] = bool(e["dependency"])
            e["points"] = json.loads(e.get("points") or "[]")   # missing before version 4
            e.setdefault("link", "seq")                         # missing before version 6
            e.setdefault("lag", 0)
            e.setdefault("line", "auto")                        # missing before version 7
            e.setdefault("z", 0.0)                              # missing before version 9
            edges.append(e)
    finally:
        con.close()
    return {"next_id": meta.get("next_id", 1), "settings": settings,
            "layered": version >= 9,       # older files get their stacking worked out
            "people": people, "sections": sections, "sprints": sprints,
            "nodes": nodes, "edges": edges}
