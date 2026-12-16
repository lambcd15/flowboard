"""Export the flowchart or the Gantt chart to PDF, SVG or a printer.

PDF/print layouts
  fit   shrink (or grow) the whole thing onto one page of the chosen size
  tile  print at a fixed scale (100% = same size as on screen at 100% zoom)
        across as many pages as needed, to tape together for a wall chart
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

from PySide6.QtCore import QMarginsF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QRadioButton,
                               QSpinBox, QVBoxLayout, QWidget)

from . import gantt
from .gantt import GanttPainter, build_layout

PAGE_SIZES = [("A4", QPageSize.A4), ("A3", QPageSize.A3), ("A2", QPageSize.A2),
              ("A1", QPageSize.A1), ("A0", QPageSize.A0), ("Letter", QPageSize.Letter),
              ("Legal", QPageSize.Legal), ("Tabloid / Ledger", QPageSize.Tabloid)]


@dataclass
class Source:
    """Something that can be drawn: its size and a draw(painter, target, source) function."""
    rect: QRectF
    draw: Callable[[QPainter, QRectF, QRectF], None]
    prepare: Callable = None     # context manager used while drawing


@dataclass
class ExportOptions:
    what: str = "flow"           # "flow" or "gantt"
    page: QPageSize.PageSizeId = QPageSize.A4
    orientation: str = "auto"    # "auto", "portrait", "landscape"
    layout: str = "fit"          # "fit" or "tile"
    scale: int = 100             # percent, for tile
    margin_mm: float = 10
    title: bool = True
    only: tuple | None = None    # (node ids, edge ids): export just these, cropped to them


# ---------------------------------------------------------------- sources
@contextmanager
def _clean_scene(scene):
    """Hide selection highlights, handles and the dot grid while exporting."""
    keep_nodes, keep_edges = scene.selected_node_ids(), scene.selected_edge_ids()
    scene.clearSelection()
    scene.exporting = True
    try:
        yield
    finally:
        scene.exporting = False
        scene.select_ids(keep_nodes, keep_edges)
        scene.update()


def focus_items(scene, gantt_tasks=()):
    """What "only these items" means right now: the connection highlight if
    one is on, otherwise what is selected (on the flowchart, or the tasks
    picked in the Gantt table).  A selected boundary brings what's inside it,
    and arrows between chosen boxes come too.
    Returns (node ids, edge ids, description) or None if nothing is chosen."""
    if scene.highlight:
        nodes, edges = scene.highlighted_ids()
        return set(nodes), set(edges), "highlighted"
    nodes = set(scene.selected_node_ids()) | set(gantt_tasks)
    edges = set(scene.selected_edge_ids())
    for i in list(nodes):
        nodes |= set(scene.frame_contents(i))
    for e in scene.project.edges.values():
        if e.id in edges:
            nodes |= {e.src, e.dst}
        elif e.src in nodes and e.dst in nodes:
            edges.add(e.id)
    if not nodes:
        return None
    return nodes, edges, "selected"


@contextmanager
def _only_items(scene, nodes, edges):
    """Hide everything else while exporting."""
    hidden = [it for i, it in scene.node_items.items() if i not in nodes and it.isVisible()]
    hidden += [it for i, it in scene.edge_items.items() if i not in edges and it.isVisible()]
    for it in hidden:
        it.setVisible(False)
    scene.compute_gaps()              # no gaps left where hidden boxes used to be
    try:
        with _clean_scene(scene):
            yield
    finally:
        for it in hidden:
            it.setVisible(True)
        scene.compute_gaps()


def flow_source(scene, only=None) -> Source:
    def draw(p, target, source):
        scene.render(p, target, source, Qt.KeepAspectRatio)
    if only:
        nodes, edges = only
        r = QRectF()
        for i in nodes:
            if i in scene.node_items:
                r |= scene.node_items[i].sceneBoundingRect()
        for i in edges:
            if i in scene.edge_items:
                r |= scene.edge_items[i].sceneBoundingRect()
        if not r.isNull():
            return Source(r.adjusted(-20, -20, 20, 20), draw, lambda: _only_items(scene, nodes, edges))
    return Source(scene.content_rect(), draw, lambda: _clean_scene(scene))


def _keep_only(project, layout, nodes):
    """Cut a Gantt layout down to the given tasks (and the section headers
    they sit under), with the dates narrowed to fit them."""
    rows, keep_secs = [], set()
    for kind, rid in layout.rows:
        if kind == "t" and rid in nodes:
            sec = project.nodes[rid].section
            if sec is not None and sec not in keep_secs:
                keep_secs.add(sec)
                rows.append(("s", sec))
            rows.append((kind, rid))
    if not any(k == "t" for k, _ in rows):
        return layout
    layout.rows = rows
    cal = project.calendar()
    tasks = [i for k, i in rows if k == "t" and project.nodes[i].start]
    if tasks:
        first = min(cal.next_workday(project.nodes[i].start) for i in tasks) - timedelta(days=7)
        first -= timedelta(days=first.weekday())            # start on a Monday
        last = max(project.end_date(i) for i in tasks) + timedelta(days=7)
        layout.first, layout.days = first, (last - first).days + 1
    return layout


def gantt_source(project, highlight=None, only=None) -> Source:
    s = project.settings
    gantt.set_text_scale(s.gantt_text_scale)
    layout = build_layout(project, s.gantt_day_width, pad_after=12)
    if only:
        layout = _keep_only(project, layout, only[0])
    gp = GanttPainter(project, layout, s.gantt_color_by, table=True)   # full, unclipped columns
    gp.hl = highlight                                     # show a connection highlight, if one is on
    w, h = gp.size()

    def draw(p, target, source):
        k = min(target.width() / source.width(), target.height() / source.height())
        p.save()
        p.translate(target.topLeft())
        p.scale(k, k)
        p.translate(-source.topLeft())
        p.setClipRect(source)
        gp.paint(p, source, header_y=0)
        p.restore()
    return Source(QRectF(0, 0, w, h), draw)


def make_source(opts: ExportOptions, project, scene) -> Source:
    if opts.what == "flow":
        return flow_source(scene, opts.only)
    return gantt_source(project, scene.highlight, opts.only)


# ----------------------------------------------------------------- output
def _title_text(project, what, page_info="", part=False):
    kind = "Flowchart" if what == "flow" else "Gantt chart"
    kind += " (part)" if part else ""
    text = f"{project.settings.title}  —  {kind}  —  {date.today():%d %b %Y}"
    return text + (f"   ({page_info})" if page_info else "")


def _draw_title(p: QPainter, rect: QRectF, text: str, px: float):
    f = QFont()
    f.setPixelSize(max(6, round(px)))
    f.setBold(True)
    p.save()
    p.setFont(f)
    p.setPen(QColor("#1F2937"))
    p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, text)
    p.restore()


def render_pages(device, src: Source, opts: ExportOptions, project) -> int:
    """Draw onto a QPdfWriter or QPrinter.  Returns the number of pages."""
    if opts.orientation == "auto":
        landscape = src.rect.width() > src.rect.height()
    else:
        landscape = opts.orientation == "landscape"
    device.setPageLayout(QPageLayout(QPageSize(opts.page),
                                     QPageLayout.Landscape if landscape else QPageLayout.Portrait,
                                     QMarginsF(*[opts.margin_mm] * 4), QPageLayout.Millimeter))

    dpi = device.resolution()
    W, H = device.width(), device.height()          # printable area in device pixels
    title_px = 11 * dpi / 72                          # 11 pt
    head = title_px * 2.2 if opts.title else 0.0

    p = QPainter(device)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    pages = 0
    ctx = src.prepare() if src.prepare else _null()
    with ctx:
        if opts.layout == "fit":
            avail = QRectF(0, head, W, H - head)
            k = min(avail.width() / src.rect.width(), avail.height() / src.rect.height())
            target = QRectF(avail.x() + (avail.width() - src.rect.width() * k) / 2, avail.y(),
                            src.rect.width() * k, src.rect.height() * k)
            if opts.title:
                _draw_title(p, QRectF(0, 0, W, head * 0.8), _title_text(project, opts.what, part=bool(opts.only)), title_px)
            src.draw(p, target, src.rect)
            pages = 1
        else:
            k = dpi / 96 * opts.scale / 100           # board units are 96-dpi pixels
            tw, th = W / k, (H - head) / k            # board area per page
            cols = max(1, math.ceil(src.rect.width() / tw - 1e-6))
            rows = max(1, math.ceil(src.rect.height() / th - 1e-6))
            for r in range(rows):
                for c in range(cols):
                    if pages:
                        device.newPage()
                    pages += 1
                    source = QRectF(src.rect.x() + c * tw, src.rect.y() + r * th, tw, th) & src.rect
                    target = QRectF(0, head, source.width() * k, source.height() * k)
                    if opts.title:
                        info = f"page {pages} of {rows * cols} · row {r + 1}, column {c + 1}"
                        _draw_title(p, QRectF(0, 0, W, head * 0.8),
                                    _title_text(project, opts.what, info, bool(opts.only)), title_px)
                    p.save()
                    p.setClipRect(target)
                    src.draw(p, target, source)
                    p.restore()
    p.end()
    return pages


@contextmanager
def _null():
    yield


def export_pdf(path: str, opts: ExportOptions, project, scene) -> int:
    writer = QPdfWriter(path)
    writer.setResolution(300)
    writer.setTitle(project.settings.title)
    writer.setCreator("Flowboard")
    return render_pages(writer, make_source(opts, project, scene), opts, project)


def export_svg(path: str, opts: ExportOptions, project, scene):
    src = make_source(opts, project, scene)
    head = 40 if opts.title else 0
    w, h = math.ceil(src.rect.width()), math.ceil(src.rect.height() + head)
    gen = QSvgGenerator()
    gen.setFileName(path)
    gen.setResolution(96)
    gen.setSize(QSize(w, h))
    gen.setViewBox(QRect(0, 0, w, h))
    gen.setTitle(project.settings.title)
    p = QPainter(gen)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.fillRect(QRectF(0, 0, w, h), QColor("white"))
    ctx = src.prepare() if src.prepare else _null()
    with ctx:
        if opts.title:
            _draw_title(p, QRectF(12, 0, w - 24, head), _title_text(project, opts.what, part=bool(opts.only)), 15)
        src.draw(p, QRectF(0, head, src.rect.width(), src.rect.height()), src.rect)
    p.end()


def print_pages(printer, opts: ExportOptions, project, scene) -> int:
    return render_pages(printer, make_source(opts, project, scene), opts, project)


# ----------------------------------------------------------------- dialog
class ExportDialog(QDialog):
    """Pick what to export, the format and the page setup."""

    def __init__(self, project, current: str, printing=False, parent=None, focus=None):
        super().__init__(parent)
        self.project = project
        self.printing = printing
        self.setWindowTitle("Print" if printing else "Export")
        v = QVBoxLayout(self)
        form = QFormLayout()

        what_row = QHBoxLayout()
        self.r_flow, self.r_gantt = QRadioButton("Flowchart"), QRadioButton("Gantt chart")
        (self.r_flow if current == "flow" else self.r_gantt).setChecked(True)
        what_row.addWidget(self.r_flow)
        what_row.addWidget(self.r_gantt)
        what_row.addStretch()
        form.addRow("What", self._wrap(what_row))

        self.fmt = QComboBox()
        self.fmt.addItem("PDF", "pdf")
        self.fmt.addItem("SVG (vector image, one big page)", "svg")
        self.fmt.currentIndexChanged.connect(self._update)
        if not printing:
            form.addRow("Format", self.fmt)

        self.page = QComboBox()
        for name, pid in PAGE_SIZES:
            self.page.addItem(name, pid)
        form.addRow("Page size", self.page)

        self.orient = QComboBox()
        for name, key in [("Automatic", "auto"), ("Portrait", "portrait"), ("Landscape", "landscape")]:
            self.orient.addItem(name, key)
        form.addRow("Orientation", self.orient)

        lay_row = QHBoxLayout()
        self.r_fit = QRadioButton("Fit on one page")
        self.r_tile = QRadioButton("Across pages at")
        self.r_fit.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.r_fit)
        grp.addButton(self.r_tile)
        self.scale = QSpinBox()
        self.scale.setRange(10, 400)
        self.scale.setValue(100)
        self.scale.setSuffix(" %")
        self.r_fit.toggled.connect(self._update)
        lay_row.addWidget(self.r_fit)
        lay_row.addWidget(self.r_tile)
        lay_row.addWidget(self.scale)
        lay_row.addStretch()
        form.addRow("Layout", self._wrap(lay_row))

        self.margin = QSpinBox()
        self.margin.setRange(0, 50)
        self.margin.setValue(10)
        self.margin.setSuffix(" mm")
        form.addRow("Margins", self.margin)

        self.title = QCheckBox("Add title and date at the top")
        self.title.setChecked(True)
        form.addRow(self.title)

        self.focus = focus
        if focus:
            nodes, _, how = focus
            label = f"Only the {len(nodes)} {how} item(s), cropped to them, shown as on screen"
        else:
            label = "Only highlighted or selected items (select some, or highlight connections, first)"
        self.only = QCheckBox(label)
        self.only.setEnabled(bool(focus))
        self.only.setToolTip("Leave everything else out and crop to the chosen items"
                             if focus else
                             "Select items, or right-click a box → Highlight connections, first")
        form.addRow(self.only)
        v.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Print…" if printing else "Export…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._update()

    @staticmethod
    def _wrap(layout):
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _update(self):
        paged = self.printing or self.fmt.currentData() == "pdf"
        for w in (self.page, self.orient, self.r_fit, self.r_tile, self.margin):
            w.setEnabled(paged)
        self.scale.setEnabled(paged and self.r_tile.isChecked())

    def format(self) -> str:
        return "print" if self.printing else self.fmt.currentData()

    def options(self) -> ExportOptions:
        return ExportOptions(what="flow" if self.r_flow.isChecked() else "gantt",
                             page=self.page.currentData(), orientation=self.orient.currentData(),
                             layout="fit" if self.r_fit.isChecked() else "tile",
                             scale=self.scale.value(), margin_mm=self.margin.value(),
                             title=self.title.isChecked(),
                             only=self.focus[:2] if self.focus and self.only.isChecked() else None)


def ask_export_path(parent, project, opts: ExportOptions, fmt: str, folder: str) -> str | None:
    base = "".join(c for c in project.settings.title if c.isalnum() or c in " -_").strip() or "board"
    kind = "flowchart" if opts.what == "flow" else "gantt"
    kind += " - part" if opts.only else ""
    suggested = f"{folder}/{base} - {kind}.{fmt}"
    filt = "PDF files (*.pdf)" if fmt == "pdf" else "SVG images (*.svg)"
    path, _ = QFileDialog.getSaveFileName(parent, "Export", suggested, filt)
    if path and not path.lower().endswith("." + fmt):
        path += "." + fmt
    return path or None
