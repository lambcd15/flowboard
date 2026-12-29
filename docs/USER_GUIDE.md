# Flowboard – User guide

← [Back to the README](../README.md)

A free desktop app for showing clients how a job fits together. You draw boxes, notes and arrows on a board that zooms and grows as large as you need. You then schedule the same boxes on a Gantt chart with dates and people. Both pages edit the same data, so a change on one shows on the other straight away.

* **Flowchart page:** boxes in four sizes (or drag the corner to any size), sticky notes, colours, and arrow labels. Any number of arrows can link any boxes. Arrows route themselves around other boxes.
* **Gantt page:** each box becomes a task, and each arrow becomes a "this waits for that" dependency. Drag bars to move them, drag a bar's end to change its length, and assign people.
* **Output:** export to PDF at A4, A3, A2, A1, A0, Letter, Legal or Tabloid. The board can fit on one page or be split across pages at a chosen scale. You can also export to SVG, print, or export the task list to CSV for Excel.
* **Storage:** each board is a single `.flow` file, which is a plain SQLite database. Nothing is sent anywhere.

## Setup (once)

Run these from the repository folder (the one containing `run_flowboard.py`).

You need Python 3.10 or newer.

```bash
cd flowboard
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

The only dependency is **PySide6** (Qt for Python, LGPL, free). It includes everything the app needs for zooming, SVG, PDF and printing.

## Running

```bash
python run_flowboard.py                    # opens the last board you used
python run_flowboard.py path/to/job.flow   # opens a specific board
python examples/make_example.py            # creates examples/camera_rig.flow to explore
```

On Windows, run `powershell -ExecutionPolicy Bypass -File tools\make_shortcut.ps1` once. It creates Desktop and Start-menu shortcuts with the Flowboard icon that start the app without a console window.

The icon files (SVG source, PNGs, `flowboard.ico` for Windows and `flowboard.icns` for macOS) are in `flowboard/resources/`.

**Several boards at once.** Every board has its own window:

* **File → New window** (**Ctrl+Shift+N**) opens a window with an empty board.
* **File → Open in new window…** (**Ctrl+Shift+O**) opens a saved board alongside the one you're in.
* The **Window** menu lists every open board and switches between them. **Ctrl+W** closes the current window.
* If you open a board that's already open in another window, Flowboard switches to that window rather than opening it twice.
* **Ctrl+Q** closes every window (each asks about unsaved work) and remembers which boards were open, so they all come back next time you start Flowboard. Closing the last window by itself reopens just that board.

**File → Open recent** lists your last 12 boards, newest first. **Ctrl+Shift+1…9** opens the top nine directly. Boards that have been moved or deleted show as *(missing)*, and *Remove missing boards* tidies them away.

## Daily use

### Flowchart

| Key | Action |
|---|---|
| **B** | New box at the mouse. Start typing straight away. |
| **1 / 2 / 3 / 4** | New small / medium / large / wide box |
| **N** | New sticky note |
| **+ on a box's side** | Hover a box and click the **+** on any side. If a box already sits just beyond that side (lined up, within about 160 units), the two are linked with an arrow from the box you clicked. Otherwise a new box of the same size appears there, already linked, ready to type in. **Shift+click** always makes a new box. |
| **Ctrl+arrow key** | Same as clicking that side's **+** on the selected box (add Shift to force a new box) |
| **Shift+B** / **Shift+R** | New box below / to the right of the selected box, already linked |
| **A** | Arrow tool: drag from one box to another. Press Esc or A again to stop. |
| **L** | Link the selected boxes in the order you clicked them (Shift+click to select several) |
| **C** | Colour menu, then press 1–9 |
| **Enter / F2**, double-click | Edit a box's text. Press **Esc** or **Ctrl+Enter** (or click away) to finish. |
| **Del** | Delete. **Ctrl+D** duplicates. **Arrow keys** nudge (hold Shift for fine moves). |
| **Ctrl+C / Ctrl+X / Ctrl+V** | Copy, cut and paste. Pastes at the mouse, into this board or any other Flowboard window. A copy also pastes into Word, PowerPoint, Outlook or Teams as a large, sharp picture of the items as they look on the board. |
| **] / [** | Bring to front / send to back |
| **Ctrl+wheel** | Zoom at the mouse. **F** fits everything on screen, **Ctrl+0** returns to 100%. **Ctrl+= / Ctrl+−** and the **− / +** buttons beside the zoom % in the status bar step 5% at a time (hold a button to keep going). |
| **Space+drag** / middle-drag | Pan |
| **G** | Snap to grid on/off |
| **T** / **Shift+T** | Show dates on boxes on/off / show people on boxes on/off |
| **Ctrl+1 / Ctrl+2 / Ctrl+3** | Flowchart / Gantt / Tasks page |
| **Ctrl+F** | Search tasks |
| **F1** | Full shortcut list |

Single-letter shortcuts only work while the board has focus. That means typing in a box or in the side panel never triggers them.

### Selecting

* **Click** selects one item. **Shift+click** (or Ctrl+click) adds an item to the selection or takes it out again.
* **Alt+click** where things overlap (as in KiCad) pops up a list of **everything under the cursor**, front to back: boxes, arrows, and any boundary you're inside. Hover an entry to see it outlined on the board, then click it to select it. **Shift+Alt+click** adds it to the selection instead. The right-click menu has the same list under *Select under cursor* whenever things overlap.
* **Esc** deselects, wherever the keyboard focus is in the window. If a highlight is showing, the first Esc clears that and the second deselects. While typing, Esc finishes the text, and in a Gantt table cell it cancels the edit.
* **Drag on empty board** to draw a selection box. **Shift+drag** adds to the current selection, and **Alt+drag** removes from it.
* **Selection filter bar** (top-left of the board) sets what a selection box, and **Ctrl+A**, pick up:
  * **Boxes / Notes / Arrows** on or off
  * **one colour only** (the list shows the colours used on the board)
  * **Wholly inside**: only items completely inside the box, rather than anything it touches

  Hide the bar under *Edit → Select*.
* **Right-click** for more options:
  * **Narrow selection to:** boxes, notes or arrows; one colour; a Gantt section; a person; late items; or unscheduled ones.
  * **Select all similar:** same colour, same section, same people, all boxes, notes or arrows, or everything linked to a box.
  * **Invert selection.**
* **Gantt:** Shift+click or Ctrl+click bars to select several. In the table, Shift+click selects a range and Ctrl+click toggles a row.

### Boundaries (sub-sections)

A boundary is a labelled, tinted frame drawn behind boxes to mark a sub-section of the flow.

* **Ctrl+G** (or *Insert → Boundary / sub-section*, or right-click a selection → *Draw a boundary around the selection*) draws one around the selected boxes and notes, with room for its title. With nothing selected, it puts an empty one at the mouse. Type the title straight away. Double-click the title strip to rename it later.
* **Move it** by dragging the **title strip** or its **border**. Everything wholly inside comes along, including smaller boundaries inside it and hand-routed arrows between those boxes. Arrow keys nudge it and its contents together.
* **Inside it, the board works as normal:** click boxes, double-click to add a box, or drag-select. Boxes don't belong to a boundary permanently. Whatever sits fully inside it when you move it goes with it, so drag a box in or out to change that.
* **Shape it** (select it first to see its handles). Edges always stay straight and every corner is rounded like an arrow bend, so you can make L-shapes, notches or any outline that wraps the boxes you want:
  * **drag an edge** to slide it in or out (level edges stay level, on the grid if snapping is on);
  * **drag a corner** (the small squares) to move it. It clicks level with its neighbours when close;
  * **drag the dot in the middle of an edge**, or **double-click an edge**, to split it into two with a new corner;
  * **double-click a corner** to remove it;
  * *Reset outline to a rectangle* (right-click, or the side panel) puts it back.

  Only what's wholly inside the shape counts as inside it, so a box in a cut-out corner stays put when you move the boundary. Each reshape is one undo step.
* Boundaries can be **nested**. A new boundary drawn inside another starts in front of it, and you can restack them like anything else (see *Front and back*).
* **Colour** with **C** or the side panel's swatches. **Border** can be solid, dashed or dotted.
* **Title** can sit **top left, top centre or top right** (side panel, or right-click → *Title position*).
* **Right-click** a boundary for:
  * **Highlight what's inside:** everything inside lights up **blue** and the rest fades. The default also shows what **feeds in** from outside (orange) and what it **leads to** outside (green), one arrow away. *Inside only* skips those.
  * **Make a Gantt section from this boundary** (its tasks go into a new section named after it), *Select everything inside*, *Title position* and *Rename*.
* **Deleting** a boundary deletes only the frame. The boxes inside stay.
* Arrows can't start or end on a boundary, and arrows run straight over boundaries without gaps.

### Front and back

Boxes, notes, boundaries and arrows all share **one stacking order**, so anything can go in front of or behind anything else:

| Key | Does |
|---|---|
| **]** / **[** | Bring to the very front / send to the very back |
| **Ctrl+]** / **Ctrl+[** | One step: in front of / behind the next thing it overlaps |

They're also in *Edit* and in the right-click **Order** menu. Each change is one undo step.

* **New things** start in sensible places. Boxes and notes go in front of everything, arrows go just under the boxes, and boundaries go at the back (or just in front of a boundary they're drawn inside).
* An **arrow in front of a box** runs straight across it. An arrow behind a box keeps the clear break where it passes it.
* Where two arrows cross, the one **further back** gets the gap. Arrows on the same level keep the circuit-diagram rule: the horizontal run gets the gap.
* Boards saved before this feature open looking exactly as they did.
* The selection filter has a **Boundaries** button. A drag-selection only picks up a boundary when the selection box covers all of it.

### Highlighting connections

Right-click a box → **Highlight connections** to see how it fits into the flow:

* **Both ways:** what leads to the box (**upstream**) is outlined in **orange**, and what it leads to (**downstream**) in **green**. The box itself gets a purple outline, and everything else fades back.
* **Downstream only** or **Upstream only.**
* **Direct links only:** just the boxes one arrow away.
* **Following loop arrows too:** by default the highlight follows flow arrows only. "Drawing only" arrows, such as feedback loops, are skipped, because they would otherwise make everything both upstream and downstream. This option includes them, and a box that is both is outlined in both colours.

A key in the bottom-left shows how many boxes are in each direction. While a highlight is on, right-click → **Select the highlighted items** turns it into a selection, so you can colour or move them all at once. **Esc** (or right-click → *Clear highlight*) clears it. Exports and prints show the highlight if one is on.

### Arrows

* **Hand-routing (like a PCB trace):** drag any straight run of an arrow to slide it sideways. Horizontal runs move up and down, vertical runs move left and right, and the runs either side stretch to stay connected. Drag a bend (●) to move it anywhere. **Double-click** an arrow to add a bend, and double-click a bend to remove it. Positions snap to the grid when snap is on (**G**).
* **Where it attaches:** a hand-routed arrow attaches to the side of the box that faces its nearest bend, so it stays attached when boxes move. Moving both boxes together carries the whole route with them. *Reset to automatic route* in the side panel undoes the hand-routing.
* **Crossing arrows:** where two arrows cross, one gets a small gap on each side of the other. On right-angle crossings the horizontal one is broken, as on a circuit diagram. Arrows that share a run from the same box (a trunk) don't get gaps.
* **Passing behind a box:** an arrow that runs behind or along a box it isn't connected to stops short with a clear gap around that box. Only arrows that actually connect touch a box.
* **Line style:** set any arrow to *Solid*, *Dashed* or *Dotted* under **Line** in its side panel. *Automatic* keeps the old rule: dashed for drawing-only arrows, solid otherwise.
* **Selected arrows** are drawn whole, with no gaps, showing their grips: squares on runs, circles on bends.

The **Properties** panel on the right edits whatever is selected:

* **Boxes:** text, colour, size, text size, Gantt section, start date, duration, **due date**, % done and people.
  * *Due by* is the date the item must be finished by. Underneath it you see how many working days are to spare, or how late the item is. **Schedule to finish on the due date** works backwards and sets the start for you.
  * *Dates on box* can be *Board setting*, *Show* or *Hide*, so you can hide dates on individual boxes (for example when showing a client) and keep them on others.
* **Arrows:** label, colour and route. The route can be auto elbow, across-then-down, down-then-across, straight, or around the right/left side. The "around" routes suit feedback loops. Each arrow also has a **Gantt link** setting:
  * **Sequential** (the default): the target starts after the source finishes.
  * **Parallel (∥):** the arrow still shows the flow, but the two tasks may run at the same time. The arrow gets a ∥ mark.
  * **Drawing only:** dashed, and ignored by the Gantt. Use it for notes and feedback loops.

  *Overlap allowed* shows how much the target may overlap the source.

### Gantt chart

**Where rows come from.** There are two sources, and they behave the same once they're in the Gantt:

* **Flowchart boxes.** Every box with *Show in Gantt chart* ticked is a row. Notes never appear.
* **Gantt-only tasks.** Click **+ Task** (or press **Insert** / **Ctrl+T** in the table) to add a task that has no box on the board. These show in *italics*.

**Sections (collapsible groups).**

* **+ Section** makes a section and moves the selected rows into it. You can also right-click rows → *Move to section*, or set *Section* in the flowchart's side panel.
* Click **▾/▸** (or the section row in the chart) to collapse or expand a section. *Collapse all* and *Expand all* do every section at once.
* The section row shows a summary bar from its first start to its last finish, plus totals.
* Right-click a section to rename it, recolour it, move it up or down, add a task to it, or delete it. Deleting a section keeps its tasks.
* **From your flowchart headings:** on the flowchart, Shift+click your heading boxes (e.g. *Z Axis*, *Cameras and lights*…), then choose *Edit → Make Gantt sections from selected boxes*. Each heading becomes a section, and every box its arrows lead to joins it. The heading boxes themselves leave the Gantt, because the section row replaces them.

**Shuffling rows.** By default, rows follow the links (predecessors first). You can put them in any order:

* **Table:** drag rows up or down. A blue line shows where they'll land.
* **Chart:** drag a bar straight up or down. Dragging sideways still changes the dates; the app decides from your first movement. You can also drag the empty part of a row.
* **Keyboard:** select rows and press **Alt+↑ / Alt+↓**.
* **Menu:** right-click → *Move row* → up, down, to the top of the section, or to the bottom of the section.

Dropping a row into another section moves the task into that section. Dragging a section header moves the whole section. Once you've shuffled a section, its order sticks, and new tasks join at the bottom. *Move row → Automatic order* (for one section, or everywhere) goes back to following the links.

**Linking tasks.** Every link is an ordinary arrow, so it shows on both pages. There are three ways to make one:

* draw arrows on the flowchart
* type IDs in the **Depends on** column (e.g. `12, 15`)
* hover a bar, then drag the **blue dot** past its end onto another bar

The **ID** column is each task's permanent number.

**Selecting and moving several tasks.**

* **Shift+drag** on the chart, starting anywhere that isn't a bar, draws a selection box. Every task whose bar it touches (or, for an unscheduled task, whose row it touches) joins the selection, and the table follows.
* **Shift+click** or **Ctrl+click** bars to add or remove single tasks. In the table, Shift selects a range and Ctrl toggles a row.
* **Moving a group:** drag any selected bar **sideways** and all the selected tasks move by the same number of days, which is one Ctrl+Z to undo. Drag **up or down** to move all their rows together. Dragging a bar's right end still resizes just that one task.
* **A plain click** on one bar of a selected group selects just that task.

**Highlighting connections** works here too. Right-click a task → **Highlight connections**: upstream rows are tinted **orange**, downstream rows **green**, the task itself **purple**, and the rest are faded. The highlight is shared with the flowchart: start it on either page and both show it. A key at the top right of the Gantt shows the counts. **Esc** or *Clear highlight* clears it everywhere. Gantt exports show the highlight while it's on.

**Deleting links.** A link in the Gantt is the same arrow as on the flowchart, so deleting it removes both, and **Ctrl+Z** brings it back.

* **Click a link line** in the chart to select it (it glows blue), then press **Delete**.
* **Right-click a link line** for *Delete link*, *Sequential / Parallel*, *Remove overlap* and *Select both tasks*.
* **Right-click a task** → *Links into this task* or *Links out of this task* → delete any one link.
* **Clear the Depends on cell** (Del) to delete every link into a task.
* If a link runs through a note or a box that isn't in the Gantt (A → note → B), deleting it removes only the arrow into B, so A's arrow to the note stays.

**Both directions.**

* **Gantt → flowchart:** *Build flowchart from Gantt tasks* (or right-click → *Put on flowchart*) lays the Gantt-only tasks out as linked boxes below your existing board. Layers follow the dependencies, and boxes are coloured by section.
* **Flowchart → Gantt only:** right-click → *Take off flowchart (keep as Gantt task)*, or use the button in the box's side panel.

**Editing.**

* **In the table:** double-click a cell. Start, Days, End, Done and Depends on can all be edited, and People opens a tick list.
* **Del key in the table:** in Start it unschedules, in People it clears, and in Depends on it removes the links. In ID/Task it deletes a Gantt-only task, or takes a flowchart box out of the Gantt (the box stays).
* **In the chart:**
  * drag a bar to move it
  * drag its right end to change the length
  * double-click an empty row to schedule from that day
  * double-click a bar to jump to its box
  * right-click for more

**Due dates (targets to work towards).**

* Set one in the **Due** column (double-click), in a box's side panel, or by right-clicking a bar → *Due by <that day>*.
* Each row gets a small amber flag at its due date. If the task will finish after it, the flag turns red, the bar gets a red outline and the overrun is hatched. The toolbar also counts how many tasks will miss their due date.
* Right-click → **Schedule to finish on the due date** plans backwards from the due date.
* Due dates don't move tasks. They only warn you.
* **Whole-job target date** (*Edit → Board settings*) draws a line across the chart and warns about any task that finishes after it.

**Dates on flowchart boxes.** Boxes show both start and end (`1 Dec → 7 Dec`), or `Start 1 Dec · End 7 Dec` if you choose that under *View → Date style on boxes*. They also show the due date, in red with ⚠ if it will be missed. **T** hides or shows dates on every box that's set to *Board setting*, and **Shift+T** does the same for people. On small boxes the dates take priority and the people are dropped first.

**Text size (for presenting).**

* Use **Text: A− [100%] A+** on the Gantt toolbar to scale everything on the Gantt page together, from 50% to 300%. A− and A+ step 5% at a time; the list has quick picks. It scales: task names, dates, row heights, the date header, and the labels beside the bars.
* Shortcuts: **Ctrl+wheel** over the table, **Ctrl+Shift+wheel** over the chart, or **Ctrl+Shift+= / Ctrl+Shift+−** (**Ctrl+Shift+0** resets to 100%).
* The size is saved with the board, and PDF/SVG exports of the Gantt use it too.
* When the text gets bigger than a day is wide, the date header switches to weekly labels on its own. Zoom in (**Ctrl+wheel**) to get day numbers back.

**Timeline range.** *Timeline from … to …* sets any date range: months, years, whatever the job needs. Exports use the same range, which makes it handy for printing one period. Gantt exports (PDF, SVG and print) include the full task table: ID, Task, People, Start, Days, End, Due, Done and Depends on. Each column is as wide as its longest entry, so nothing is cut off, and columns that are empty for every task are left out. *Fit to tasks* goes back to automatic. If tasks fall outside a fixed range, the toolbar says how many. **Zoom** runs from *Days (wide)* to *Years*, and **Ctrl+wheel** zooms smoothly.

**Scheduling.**

* Durations count working days. Weekends are skipped by default, and you can add holidays under *Edit → Board settings*.
* **Keep dependants after predecessors** pushes later tasks back when an earlier one moves or grows. Tasks are never pulled earlier.
* **Auto-schedule from links** dates every unscheduled task.
* **Overlaps.** Tasks linked in sequence normally run one after the other. If you drag a task, or type a start date, so that it starts before the task it follows has finished, Flowboard **keeps the overlap** rather than pushing it back.
  * The overlapping days are cross-hatched in **purple**, the bar gets a purple outline, and the link turns into a purple dashed line.
  * The flowchart box shows *⧉ overlaps 2d*, and the toolbar counts the overlaps.
  * The overlap stays as a fixed amount: if the earlier task grows, the later one moves with it and keeps the same overlap.
  * Right-click the task for:
    * **Remove overlap**, which starts it after the task it follows again.
    * **Allow it: make those links parallel**, which keeps the flow arrow but drops the flag.
    * **Links into this task**, to switch each incoming link between sequential and parallel.
  * To turn the purple flags off for the whole board, use *Edit → Board settings*.
* **Parallel links** are shown in the Gantt as teal dotted start-to-start connectors. They keep the row order but never move dates.
* A loop of links can't be scheduled, and the toolbar says where it was broken. Set that arrow to *Drawing only*.

### Tasks and progress

Every task (a box in the Gantt, or a Gantt-only task) can be tracked as in Microsoft Planner:

* **Tick it off:** click the **circle** in the top-left corner of the box, press **X** with boxes selected, or tick the **Done** column in the Gantt. Ticking a task off sets it to *Completed* at 100% and records today's date. Clicking again un-ticks it.
* **Progress** has three states, set in the side panel under *Progress and details*: an empty circle for *Not started*, a half-filled one for *In progress*, and a green tick for *Completed*. It keeps in step with **% done**: anything above 0% is *In progress*, and 100% is *Completed*.
* **Priority:** *Urgent* (red **!!**), *Important* (orange **!**), *Medium* (no badge) or *Low* (blue **↓**), shown in the top-right corner of the box.
* **Labels:** coloured tags shared across the whole board, drawn as small bars along the top of the box. In the side panel, click a label to put it on or take it off, or type a new one and press Enter. Rename, recolour and delete labels with *Edit…* there, or with *Edit → Labels…*. Deleting a label takes it off every task.
* **Checklist:** small steps inside one task. Type an item and press Enter to add it. Tick items as you go, double-click to reword one, and select one and press Delete to remove it. The box shows ☑ 1/3.
* **Notes:** a longer description, for things like part numbers, links or what the client asked for.
* Finished tasks are **struck through** on the flowchart and in the Gantt table, and their Gantt bar ends with a green tick and the date.
* With several tasks selected, progress, priority and labels change for all of them at once.
* Turn the marks off with *View → Show tick boxes, priority and labels on boxes*. The information stays, it just isn't drawn.

### The Tasks page

The third tab, **Tasks** (**Ctrl+3**), shows every task the way Planner does.

* **Board:** cards in columns. Use **Group by** to choose the columns:
  * **Section**: your Gantt sections (Planner's buckets). *+ Section* adds one.
  * **Progress**: Not started, In progress, Completed.
  * **Priority**: Urgent, Important, Medium, Low.
  * **Assigned to**: one column per person, plus Unassigned.
  * **Label**: one column per label, plus No label.
  * **Due**: Late, Today, Tomorrow, This week, Next week, Later, No date.

  **Drag cards between columns** to change that thing. Dragging to *Completed* ticks the task off, to *Sam* assigns it to Sam (instead of the person whose column it came from), and to *Next week* sets the due date to next Friday. Tick the circle on a card to mark it complete. Finished cards sink to the bottom of their column. *+ Add task* at the bottom of a column adds a task that already belongs there.
* **List:** a table of every task. Click a column heading to sort by it, tick the first column to complete a task, and double-click the name to rename it.
* **Details** (on the right): name, section, people, start and due dates, plus progress, priority, labels, checklist and notes. *Show on flowchart* jumps to the box.
* Tasks added here live in the Gantt chart. Put them on the flowchart from the Gantt (right-click → *Put on flowchart*) whenever you like.

### Sprints

Sprints are short, fixed periods of work (two weeks by default). You pull tasks into a sprint from the backlog, work through them, and move whatever isn't finished on at the end. Open them from Tasks page → **Sprints**.

* **+ Sprint** adds a sprint starting the Monday after the last one and ending on the Friday two weeks later. Rename it, change its dates and write its **goal** on the right.
* **Put tasks in a sprint:** on the **Board**, choose *Group by → Sprint* and drag cards from *Backlog* into a sprint's column. You can also pick the sprint in a task's details. Tasks in no sprint are the **backlog**.
* **Start** makes a sprint the active one (only one at a time). The Filter menu's *Current sprint* always means the active one.
* **Complete…** closes the sprint and asks where its unfinished tasks should go: the next sprint or the backlog. The sprint remembers what was in it, so its burndown and velocity still make sense afterwards. Completed sprints' tasks leave the board.
* **Burndown:** for the selected sprint, the blue line is the work left at the end of each day, and the grey dashed line is the ideal pace (flat over weekends and holidays). Work counts as done on the day a task was ticked off. Count work in **working days** (each task's duration) or in **tasks**.
* **Velocity:** for each completed sprint, how much was committed (grey) and how much was finished (blue), with the average. Use it to judge how much to put in the next sprint.
* **Show its tasks** filters every page to the sprint and opens its board.
* **Delete** removes a sprint and sends its tasks back to the backlog.

### Month views

* **Calendar** (Tasks page → *Calendar*): a month at a time, Monday first, like Planner's *Schedule*.
  * Scheduled tasks are **bars** from start to finish, and tasks with only a due date show as an amber **Due** chip (red when late). Finished tasks are grey with a green tick. Weekends and holidays are shaded, and today is circled.
  * **Drag a bar to another day** to move the task. It keeps its length, and lands on the next working day if you drop it on a weekend. Dragging a *Due* chip changes the due date.
  * **Click** a bar to see its details on the right, and **double-click an empty day** to add a task starting that day.
  * When a week is too full, a cell shows **+3 more**. Click it for that day's list.
  * **◀ ▶** change month (or **PgUp / PgDn**, or Ctrl+wheel), and **Today** comes back to this month. The search and filters apply here too.
* **Gantt by month** (Gantt page, beside *Fit to tasks*): **Month** shows this month fitted to the width of the chart, and **◀ ▶** step to the previous or next month. *Fit to tasks* goes back to the whole job.

### Search and filters

The bar above the pages searches and filters tasks on **all three pages at once**:

* **Search** (**Ctrl+F**) looks through task names, notes, checklist items, labels, people, section names and task numbers (`#12`). Every word you type must appear.
* **Filter** picks tasks by **progress** (or *Hide completed tasks*), **due date** (late, today, tomorrow, this week, next week, this month, will finish after its due date, no due date), **priority**, **who it's assigned to** (or unassigned), **labels** and **section**. Within one group, any ticked choice matches. Across groups, a task must match them all. The menu stays open while you tick.
* The bar shows what's on and how many tasks match (*3 of 12 tasks*). **Clear filters** shows everything again.
* Tasks that don't match are left out of the Tasks page and the Gantt (empty sections hide too), and **fade back** on the flowchart so you can still see where they sit.

### Sharing a board with other people

Several people can open the same board and edit it at once: tick tasks off, add tasks, move things on the Gantt, and update the flowchart. Everyone's changes merge automatically. There's no server and nothing to pay for: the board lives in a folder you already share, such as **OneDrive, SharePoint, a Teams channel's files or a network drive**.

**To share a board:** *File → Sharing → Share via a shared folder…*, then pick a folder that OneDrive (or similar) keeps in sync. Flowboard puts the board there, and this window now edits the shared copy. The title bar says *(shared)* and the status bar shows **● Shared**. Then share that folder with your colleagues the usual way (OneDrive's *Share*, or a Teams channel).

**To join:** open the `.flow` file from the shared folder (*File → Open…*). Flowboard notices it's shared and asks **who you are**, so it can show *My tasks* and tell others you're there. Everyone needs Flowboard installed (this version or newer).

How it behaves:

* **Your edits are written to the folder a second or so after you make them**, and other people's appear within a few seconds of OneDrive syncing them. *File → Sharing → Sync now* (**F5**) checks straight away. Ctrl+S simply makes sure everything is written.
* Merges wait while you're typing in a box, dragging, or have a dialog open, so nothing jumps under your mouse. Your selection is kept.
* **If two people change the same thing,** the later change wins. Different things (Sam renames a task while Jo changes its due date) both stay. A deleted task stays deleted unless someone adds it back afterwards.
* **Undo** only undoes *your* changes, never somebody else's.
* **Working offline is fine:** your edits wait in your own file and merge when OneDrive catches up. New tasks made offline by different people never clash, because each person's new items get numbers ending in their own two digits (for example `1207`, `1307`). The status bar tooltip shows yours.
* **The status bar** shows who else has the board open now. Hover over it for everyone who has joined.
* **My tasks** (beside the search box, once Flowboard knows who you are) filters every page to the tasks assigned to you. Change who you are with *File → Sharing → Who am I…*.
* **Stop sharing in this window** saves a private copy and switches to it. The shared board carries on for everyone else.

What's in the shared folder:

| File | What it is |
|---|---|
| `Job.flow` | The board as it was when it was shared. It isn't rewritten afterwards. |
| `Job.flow-sync/changes-<id>.jsonl` | One file per person: their edits, one per line. Only that person's Flowboard writes to it, so OneDrive never has two versions of one file to fight over. |
| `Job.flow-sync/people/<id>.json` | Who has the board open, and when they were last seen |
| `Job.flow-sync/share.json` | Which board this is |

Don't edit or delete these files. To keep a snapshot of the board as it is now, use *File → Save as…* to save a private copy (that copy is no longer shared). If OneDrive ever makes a "conflict copy" of a changes file, Flowboard reads it too: the same edit read twice changes nothing.

> Sharing works through your folder service's permissions: Flowboard adds no accounts or passwords of its own. Anyone who can open the folder can edit the board.

### Export and print

Press **Ctrl+E** (Export) or **Ctrl+P** (Print), then choose:

* **What:** flowchart or Gantt (defaults to the page you're on).
* **Format:** PDF or SVG. SVG gives one vector image of everything and suits documents or further editing in Inkscape.
* **Page size and orientation.** Automatic picks landscape for wide content.
* **Fit on one page**, or **Across pages at N%.** At 100%, the PDF prints at the same size as the screen at 100% zoom. Use it for wall charts on A4 sheets, or for A1/A0 at a print shop.
* Title and date at the top (optional).
* **Only highlighted or selected items.** Turn on a highlight (right-click a box → Highlight connections) or select some items first. The export then holds just those boxes, boundaries and arrows, shown as on screen and cropped to the area they cover. A selected boundary brings what is inside it, and arrows between chosen boxes come too. On the Gantt chart it keeps only those tasks and their section headers, with the dates narrowed to fit them.

*File → Export tasks to CSV* writes ID, section, task, whether it's on the flowchart, people, dates, days, due date, days to spare, % done and dependencies. The file opens directly in Excel.

## Your data and backups

* **Autosave:** once a board has been saved with a name, every change is saved about 1.5 seconds later. A new, unnamed board asks you to save it when you close it.
* **Crash-safe saves:** each save writes a temporary file first, keeps the previous version as `name.flow.bak`, and then swaps the new file in. A crash mid-save can't damage the board.
* **Undo:** up to 200 steps (**Ctrl+Z** / **Ctrl+Y**), covering both pages.
* **Off-machine copy:** keep boards in a folder that your external-drive backup already copies. Each `.flow` file is self-contained.

### The `.flow` file (the "backend")

A `.flow` file is an SQLite database. You can open it with the free *DB Browser for SQLite* or query it from Python:

| Table | Contents |
|---|---|
| `nodes` | Boxes, notes and Gantt-only tasks: position, size, text, colour, `start_date`, `duration` (working days), `progress`, `in_gantt`, `on_flow` (0 = Gantt-only), `section_id`, `deadline` (due date), `show_dates`, `gantt_row` (hand-set row order), `status` (todo / doing / done), `done_on`, `priority`, `labels` and `checklist` (JSON), `notes`, `sprint_id` |
| `sprints` | Sprints: name, `start_date`, `end_date`, `goal`, `state` (planned / active / closed), `members` (JSON task ids, recorded when completed), `closed_on` |
| `sections` | Gantt sections: name, colour, `collapsed`, `sort_order` |
| `edges` | Arrows: `src` → `dst` node ids, label, colour, route style, `dependency` flag, `points` (JSON bends of a hand-routed arrow) |
| `people` | Name and colour |
| `node_people` | Which people are assigned to which box |
| `meta` | Board settings (title, weekends, holidays, …) as JSON |

```python
import sqlite3
con = sqlite3.connect("job.flow")
for text, start, days in con.execute("SELECT text, start_date, duration FROM nodes WHERE in_gantt=1"):
    print(text, start, days)
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: PySide6` | Activate the venv (`.venv\Scripts\activate`), then run `pip install -r requirements.txt` |
| The mouse pointer is hard to see over boxes | The pointer now changes only when it needs to (arrow, resize, hand-route grips). If it still disappears, check your system's "hide pointer while typing" setting: Windows → Mouse properties → Pointer Options, which hides the pointer after you type into a box until you move the mouse. |
| A single-letter shortcut does nothing | Click an empty part of the board first so it has keyboard focus |
| A board won't open ("damaged") | Copy `name.flow.bak` to `name.flow` to restore the previous save |
| Text looks tiny in a fitted PDF | The board is large for the page. Choose a bigger page or *Across pages at 100%* |
| A bar jumps back when moved earlier | That happens when you move the task it follows. Dragging the task itself keeps the overlap and flags it. If you want them side by side with no flag, set the link to *Parallel* |
| Gantt rows are in a strange order | Rows follow the dependency arrows, then position on the board. Check the arrow directions. |
| The app opens off-screen after changing monitors | Delete the saved window position: on Windows, the registry key `HKCU\Software\Flowboard`. On macOS, `~/Library/Preferences/com.flowboard.Flowboard.plist`. |

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests cover working-day maths, dependency ordering and loops, auto-scheduling, conflict detection, arrow routing, save/load round trips, undo, and typing into boxes without triggering shortcuts. They also cover dragging Gantt bars and PDF/SVG export. They run without opening a window.

## Code map

| File | What it does |
|---|---|
| `flowboard/model.py` | `Project`: the single source of truth, undo, and change signals both pages listen to |
| `flowboard/schedule.py` | Working days, dependency order, auto-schedule, conflicts (pure Python) |
| `flowboard/routing.py` | How arrows run between boxes (pure Python) |
| `flowboard/storage.py` | SQLite save/load |
| `flowboard/canvas.py` | Flowchart board: boxes, notes, arrows, zoom, pan, keyboard |
| `flowboard/panels.py` | Properties panel, people, settings and shortcut dialogs |
| `flowboard/tracking.py` | Progress, priority, labels, checklist and notes editors, and the labels dialog |
| `flowboard/filters.py` | Search and filter rules, due-date windows and board buckets (pure Python) |
| `flowboard/tasks.py` | The Tasks page (list, board, details) and the search / filter bar |
| `flowboard/calendar_view.py` | The month calendar on the Tasks page |
| `flowboard/months.py` | Month maths and calendar bar stacking (pure Python) |
| `flowboard/sprints_view.py` | Sprints: list, editor, complete dialog, burndown and velocity charts |
| `flowboard/sync.py` | Shared-folder sync: change files, newest-edit-wins merging, clocks, presence (no GUI) |
| `flowboard/sync_ui.py` | File → Sharing menu, timers, "who am I", the status-bar indicator |
| `flowboard/gantt.py` | Gantt table, interactive chart, and the painter shared with export |
| `flowboard/layout.py` | Auto-layout used when Gantt tasks are put on the flowchart (pure Python) |
| `flowboard/export.py` | PDF/SVG/print with page sizes, fit or tiled |
| `flowboard/main_window.py` | Menus, shortcuts, files, autosave |

Boards saved by the first version of Flowboard open normally and are upgraded the next time they're saved.

Ideas that would be easy to add later: box templates for standard job stages, an "export to client" pack (flowchart PDF + Gantt PDF in one file), and milestones (zero-length tasks shown as diamonds).
