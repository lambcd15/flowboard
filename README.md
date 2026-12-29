<div align="center">

<img src="flowboard/resources/icon_128.png" alt="Flowboard icon" width="96">

# Flowboard

**Draw how a job fits together, then schedule it, in one place.**

A free desktop app for flowcharts and Gantt charts that share the same data.
Sketch the work as boxes and arrows, and the same boxes become tasks on a timeline.
Change a date in either view and the other updates straight away.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/GUI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white)
![Storage](https://img.shields.io/badge/storage-SQLite-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Cost](https://img.shields.io/badge/cost-%240%20forever-success)
![License](https://img.shields.io/badge/license-MIT-blue)

<img src="docs/images/flowchart.png" alt="The flowchart page: boxes, notes and arrows on an endless board, with the properties panel on the right" width="100%">

</div>

---

## Why Flowboard?

Clients understand a picture faster than a spreadsheet, and you need dates and people to actually run the job. Flowboard keeps both views in step:

- **One source of truth.** Every box on the flowchart can be a task on the Gantt chart, and every arrow is a dependency. Edit either one and both stay in step.
- **Offline and private.** A board is one `.flow` file on your own computer, a plain SQLite database. There are no accounts, no cloud and no subscriptions.
- **Several boards at once.** Each board opens in its own window, and the Window menu switches between them. When you quit, every open board is remembered and reopens next time.
- **Keyboard-fast.** **B** adds a box and you start typing straight away. **Shift+B** adds the next step, already linked. Click the **+** on any side of a box to grow the flow in that direction.
- **Presentation-ready.** You can export a PDF at any page size from A4 to A0, export SVG, or print. The Gantt text scales in 5% steps up to 300% for a meeting-room screen.

## Features

<table>
<tr>
<td width="50%" valign="top">

### Flowchart
- Endless, zoomable board (**Ctrl+wheel**, **Space+drag** to pan)
- Boxes in four sizes or any size, sticky notes, nine soft colours or any colour
- **Boundaries** (Ctrl+G): labelled, tinted frames around groups of boxes that mark sub-sections. Drag the title to move everything inside, and turn one into a Gantt section with a click. Reshape the outline into any straight-edged shape (L-shapes, notches) by dragging and splitting its edges.
- Arrows that **route around boxes**. You can also **drag them by hand like PCB traces**: slide a straight run, move a bend, double-click to add one
- **Solid, dashed or dotted** lines for any arrow or boundary border
- **Line gaps** where arrows cross, and a clear break where an arrow passes a box it doesn't connect to
- **+ on every side** of a box: links to the box next to it on that side, or makes a new same-size linked box there
- **Highlight connections:** right-click a box to see what leads to it (orange) and what it leads to (green), with everything else faded. Right-click a boundary to light up **what's inside** (blue) and what feeds into and out of it
- **Front and back for everything:** boxes, notes, boundaries and arrows share one stacking order (] [ to front/back, Ctrl+] Ctrl+[ one step)
- **Alt+click** to pick from everything under the cursor when things overlap, as in KiCad
- **Shift-select**, filtered drag-selection (boxes, notes or arrows, by colour), and right-click *narrow / select similar*
- Each box can show start and end dates, the due date and people, or hide them

</td>
<td width="50%" valign="top">

### Gantt chart
- Tasks from the flowchart **plus Gantt-only tasks**, with one-click *Build flowchart from Gantt tasks*
- **Collapsible sections** with summary bars, and an option to make them from your flowchart headings in one step
- Drag bars to move them, drag the end to resize, **drag up/down to reorder rows**
- Link tasks by typing IDs, or by dragging from a bar's dot to another bar
- Working-day maths (skips weekends and your holidays), auto-schedule, and *keep dependants after predecessors*
- **Due dates** with red flags and hatched overrun, plus a whole-job **target date**
- **Overlaps on purpose:** drag a task to start before the one it follows and the overlap is kept and cross-hatched in purple. You can also mark the link **parallel (∥)** so the tasks run side by side with no flag.
- Timeline from days to years, any date range you choose, and text scaled from 85% to 300% for presenting

</td>
</tr>
</table>

### Tasks and progress (Planner-style)
- **Tick tasks off** on the flowchart (click the circle on a box, or press **X**) or in the Gantt's **Done** column. Progress shows as *Not started*, *In progress* or *Completed*, kept in step with % done, and the date each task was completed is recorded
- **Priority** (Urgent, Important, Medium, Low) as a badge on the box
- Coloured **labels** shared across the board, a **checklist** inside each task, and **notes**
- A **Tasks** page (Ctrl+3) with a Planner-style **board**, where you drag cards between columns grouped by section, progress, priority, person, label or due date, and a sortable **list**
- **Share a board** through a OneDrive, SharePoint, Teams or network folder. Everyone edits their own copy, changes merge automatically (newest edit wins, field by field), it works offline, and there's no server. **My tasks** shows each person their own
- **Sprints:** plan two-week sprints from a backlog, start and complete them (unfinished work rolls over), with a **burndown** chart and **velocity** across sprints
- **Month views:** a **calendar** grid where you drag tasks to new days, and the Gantt **one month at a time** (◀ Month ▶)
- **Search and filters** (Ctrl+F) by progress, due date, priority, people, labels and section, applied to every page at once

<p align="center">
  <img src="docs/images/gantt.png" alt="Gantt page with collapsible sections, a late task hatched in red and due-date flags" width="100%">
  <br><em>Sections, a task that will miss its due date (hatched), and the toolbar warnings.</em>
</p>

<table>
<tr>
<td width="50%"><img src="docs/images/arrows.png" alt="A hand-routed arrow with drag grips on its runs and bends"><br><em>Hand-routing an arrow: squares slide a run, circles move a bend.</em></td>
<td width="50%"><img src="docs/images/selection.png" alt="Drag-selection with arrows filtered out"><br><em>Drag-selection with <b>Arrows</b> switched off in the filter bar.</em></td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/gantt_presenting.png" alt="The Gantt page at 175% text size"><br><em>175% text size for presenting on a screen.</em></td>
</tr>
</table>

## What's new

| Date | Feature |
|---|---|
| 30 Dec 2026 | Copy/paste, *Duplicate* and **CSV export** carry progress, priority, labels, checklist, notes and sprint. The side-panel command list covers the Tasks page and sharing |
| 29 Dec 2026 | **Shared boards**: share through a OneDrive / SharePoint / Teams folder and everyone's edits merge automatically, with who's-here, **My tasks**, and offline editing |
| 29 Dec 2026 | **Sprints**: backlog, sprint board, start and complete (unfinished tasks roll over), **burndown** and **velocity** charts |
| 29 Dec 2026 | **Month views**: a Planner-style **calendar** (drag tasks to new days, double-click to add) and the **Gantt by month** with ◀ ▶ |
| 29 Dec 2026 | **Tasks page** with Planner-style **board** and **list** views, and **search and filters** that apply to the flowchart, Gantt and Tasks pages together |
| 29 Dec 2026 | **Tick tasks off** with Planner-style progress (Not started, In progress, Completed), plus **priority**, coloured **labels**, **checklists** and **notes** on every task |
| 10 Dec 2026 | **Front / back ordering for everything**: boxes, notes, boundaries and arrows share one stacking order, with one-step forward/backward (Ctrl+] / Ctrl+[) |
| 10 Dec 2026 | **Alt+click to pick overlapping things** from a list, as in KiCad (hover to see each one) |
| 10 Dec 2026 | **Highlight what's inside a boundary**: inside in blue, plus what feeds in (orange) and what it leads to (green) |
| 10 Dec 2026 | **Esc deselects** from anywhere in the window (first Esc clears a highlight) |
| 10 Dec 2026 | **Boundary title position**: top left, centre or right |
| 10 Dec 2026 | **Custom boundary outlines**: drag an edge to slide it, drag a corner, split an edge (middle dot or double-click). Edges stay straight and corners are rounded like arrow bends |
| 10 Dec 2026 | **Full command list in the side panel** when nothing is selected, grouped and scrollable |
| 10 Dec 2026 | **Boundaries / sub-sections** on the flowchart (Ctrl+G): labelled frames that carry their contents when moved, can be nested, and can become Gantt sections |
| 10 Dec 2026 | **Dashed and dotted lines** for arrows and boundary borders |
| 8 Dec 2026 | **Shift+drag box selection** in the Gantt, and **moving several tasks together** |
| 8 Dec 2026 | **Highlight connections in the Gantt**, shared with the flowchart |
| 7 Dec 2026 | **Delete links from the Gantt chart**: click a link line and press Delete, or right-click it |
| 7 Dec 2026 | **Highlight connections**: upstream in orange, downstream in green |
| 7 Dec 2026 | **Multiple windows**: several boards open at once, all reopened at the next start |
| 7 Dec 2026 | **Full-width Gantt table in PDF/SVG exports**: no more cut-off columns |
| 1 Dec 2026 | Zoom buttons step 5%, and the **app icon** with a Windows shortcut script |
| 1 Dec 2026 | **Overlaps on purpose** (purple hatch) and **parallel links** |
| 1 Dec 2026 | **Open recent**, **Gantt text size** for presenting, **Shift-select** and the **selection filter**, **row reordering** in the Gantt |
| 30 Nov 2026 | **Due dates** and a whole-job target date, and start/end dates shown or hidden on boxes |
| 30 Nov 2026 | **Hand-routed arrows** (drag like PCB traces), gaps at crossings and around unrelated boxes |
| 30 Nov 2026 | **Gantt sections**, Gantt-only tasks, build the flowchart from the Gantt, and any timeline range |
| 30 Nov 2026 | **First version**: flowchart and Gantt with shared data, + buttons on box sides, PDF/SVG export, SQLite `.flow` files |

## Quick start

```bash
git clone https://github.com/lambcd15/flowboard.git
cd flowboard
python -m venv .venv
# Windows: .venv\Scripts\activate        macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run_flowboard.py examples/camera_rig.flow
```

Flowboard needs **Python 3.10+**. Its only dependency is **PySide6**, which is free (LGPL). The example board is a small camera-rig job with sections, people, due dates and a feedback loop. You can rebuild it at any time with `python examples/make_example.py`.

> **Windows:** run `powershell -ExecutionPolicy Bypass -File tools\make_shortcut.ps1` once. It puts a **Flowboard** shortcut, with the app icon, on your Desktop and in the Start menu, and the app starts without a console window. Right-click the shortcut and choose *Pin to taskbar* to keep it there.

## The 30-second tour

| Do this | Press |
|---|---|
| New box at the mouse (type straight away) | **B** (or **1–4** for S/M/L/Wide) |
| Sticky note | **N** |
| Boundary around the selection (sub-section) | **Ctrl+G** |
| Next step below / to the right, already linked | **Shift+B** / **Shift+R** |
| Draw arrows box → box | **A**, then drag |
| Link the selected boxes in click order | **L** |
| Colour | **C**, then **1–9** |
| Fit everything on screen / 100% | **F** / **Ctrl+0** |
| Show or hide dates / people on boxes | **T** / **Shift+T** |
| Flowchart ↔ Gantt ↔ Tasks | **Ctrl+1** / **Ctrl+2** / **Ctrl+3** |
| Tick a task off | **X**, or click the circle on its box or card |
| Search and filter tasks (every page) | **Ctrl+F**, then **Filter** |
| Share a board through OneDrive / Teams | *File → Sharing → Share via a shared folder…* |
| Move Gantt rows | drag, or **Alt+↑ / Alt+↓** |
| Bigger / smaller Gantt text | **Ctrl+Shift+= / −** |
| Export PDF or SVG / Print | **Ctrl+E** / **Ctrl+P** |
| Another board in its own window | **Ctrl+Shift+N** (new) / **Ctrl+Shift+O** (open) |
| Every shortcut | **F1** |

Single-letter shortcuts only work while the board has focus, so typing in a box never triggers them.

📖 **The full manual is in [docs/USER_GUIDE.md](docs/USER_GUIDE.md).** It covers every feature, export layouts, backups and troubleshooting.

## Your data

- **Autosave:** once a board has a name, every change is saved about 1.5 seconds later.
- **Crash-safe saves:** each save writes a temporary file, keeps the previous version as `name.flow.bak`, and then swaps the new file in.
- **Undo:** up to 200 steps, covering both pages.
- **Open it anywhere:** a `.flow` file is a plain SQLite database, so you can open it in *DB Browser for SQLite* or read it from Python:

```python
import sqlite3
con = sqlite3.connect("job.flow")
for text, start, days, due in con.execute(
        "SELECT text, start_date, duration, deadline FROM nodes WHERE in_gantt = 1"):
    print(f"{text:40} {start or '-':12} {days:>3}d  due {due or '-'}")
```

- **Excel:** *File → Export tasks to CSV* gives ID, section, task, people, dates, due date, days to spare and dependencies.
- **Older boards:** boards from older versions open as they are and are upgraded the next time they're saved.

## How it's built

```mermaid
flowchart LR
    subgraph UI["PySide6 user interface"]
        FC["canvas.py<br/>flowchart board"]
        GP["gantt.py<br/>table + timeline"]
        PN["panels.py<br/>side panel and dialogs"]
        MW["main_window.py<br/>menus, files, autosave"]
    end
    subgraph Core["Pure Python, unit-tested"]
        SC["schedule.py<br/>working days, ordering,<br/>auto-schedule"]
        RT["routing.py<br/>arrow routes, gaps,<br/>hand-routing"]
        LY["layout.py<br/>Gantt → flowchart layout"]
    end
    PR[("model.py<br/>Project + undo<br/>(single source of truth)")]
    DB[("storage.py<br/>.flow SQLite file")]
    EX["export.py<br/>PDF · SVG · print"]

    FC <--> PR
    GP <--> PR
    PN <--> PR
    MW --> PR
    PR --> SC
    FC --> RT
    FC --> LY
    PR <--> DB
    FC --> EX
    GP --> EX
```

The two pages never talk to each other directly. Both edit the `Project`, and both redraw when it signals a change, which is what keeps them in sync. Scheduling, arrow routing and layout are plain Python with no GUI code, so they're easy to test and to change.

| File | Responsibility |
|---|---|
| `flowboard/model.py` | Boxes, arrows, people, sections, settings; undo/redo; change signals |
| `flowboard/schedule.py` | Working-day calendar, dependency order, loop detection, auto-schedule |
| `flowboard/routing.py` | Automatic and hand-drawn arrow routes, crossings, box clearance |
| `flowboard/layout.py` | Layered layout when Gantt tasks are put on the flowchart |
| `flowboard/storage.py` | Crash-safe SQLite save/load, schema versions |
| `flowboard/canvas.py` | The board: items, zoom, pan, keyboard, selection |
| `flowboard/tracking.py` | Progress, priority, labels, checklist and notes editors, and the labels dialog |
| `flowboard/filters.py` | Search and filter rules, due-date windows and board buckets (pure Python) |
| `flowboard/tasks.py` | The Tasks page (list, board, details) and the search / filter bar |
| `flowboard/calendar_view.py` | The month calendar on the Tasks page |
| `flowboard/months.py` | Month maths and calendar bar stacking (pure Python) |
| `flowboard/sprints_view.py` | Sprints: list, editor, complete dialog, burndown and velocity charts |
| `flowboard/sync.py` | Shared-folder sync: change files, newest-edit-wins merging, clocks, presence (no GUI) |
| `flowboard/sync_ui.py` | File → Sharing menu, timers, "who am I", the status-bar indicator |
| `flowboard/gantt.py` | Gantt table, interactive chart, the painter shared with export |
| `flowboard/export.py` | PDF/SVG/print, fit to one page or across pages |

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest            # runs headless, so no screen is needed
```

The test suite covers:
- working-day maths, dependency ordering, loops, auto-scheduling and due-date slack
- arrow routing, hand-routing, crossings and box gaps
- saving and loading every schema version
- undo
- typing into boxes without triggering shortcuts
- dragging Gantt bars and rows
- filtered selection, Open recent, text scaling, and PDF/SVG export

## Roadmap ideas

- Milestones (zero-length tasks shown as diamonds)
- A one-click *client pack*: flowchart and Gantt in a single PDF
- Box templates for standard job stages
- Resource view: who is busy when
- Story points per task for sprint planning (sprints count working days or tasks today)
- A read-only web page of a shared board for people without Flowboard

## License

[MIT](LICENSE) © 2026 Christopher Lamb

You're free to use, change and share Flowboard, including in commercial work. The one condition is attribution: keep the copyright notice and licence text in any copy or substantial part you pass on.
