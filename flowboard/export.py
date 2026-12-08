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
from datetime import date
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


def flow_source(scene) -> Source:
    def draw(p, target, source):
        scene.render(p, target, source, Qt.KeepAspectRatio)
    return Source(scene.content_rect(), draw, lambda: _clean_scene(scene))


def gantt_source(project, highlight=None) -> Source:
    s = project.settings
    gantt.set_text_scale(s.gantt_text_scale)
    layout = build_layout(project, s.gantt_day_width, pad_after=12)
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
    return flow_source(scene) if opts.what == "flow" else gantt_source(project, scene.highlight)


# ----------------------------------------------------------------- output
def _title_text(project, what, page_info=""):
    kind = "Flowchart" if what == "flow" else "Gantt chart"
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
                _draw_title(p, QRectF(0, 0, W, head * 0.8), _title_text(project, opts.what), title_px)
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
                                    _title_text(project, opts.what, info), title_px)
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
            _draw_title(p, QRectF(12, 0, w - 24, head), _title_text(project, opts.what), 15)
        src.draw(p, QRectF(0, head, src.rect.width(), src.rect.height()), src.rect)
    p.end()


def print_pages(printer, opts: ExportOptions, project, scene) -> int:
    return render_pages(printer, make_source(opts, project, scene), opts, project)


# ----------------------------------------------------------------- dialog
class ExportDialog(QDialog):
    """Pick what to export, the format and the page setup."""

    def __init__(self, project, current: str, printing=False, parent=None):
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
                             title=self.title.isChecked())


def ask_export_path(parent, project, opts: ExportOptions, fmt: str, folder: str) -> str | None:
    base = "".join(c for c in project.settings.title if c.isalnum() or c in " -_").strip() or "board"
    kind = "flowchart" if opts.what == "flow" else "gantt"
    suggested = f"{folder}/{base} - {kind}.{fmt}"
    filt = "PDF files (*.pdf)" if fmt == "pdf" else "SVG images (*.svg)"
    path, _ = QFileDialog.getSaveFileName(parent, "Export", suggested, filt)
    if path and not path.lower().endswith("." + fmt):
        path += "." + fmt
    return path or None
