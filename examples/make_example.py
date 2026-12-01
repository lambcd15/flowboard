"""Create examples/camera_rig.flow – a sample board to try the app with.

    python examples/make_example.py
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import QCoreApplication  # noqa: E402  (signals need an app object)

from flowboard.model import Project  # noqa: E402


def build(start: date | None = None, showcase: bool = False) -> Project:
    QCoreApplication.instance() or QCoreApplication([])
    start = start or date.today()
    p = Project()
    p.set_settings(title="Core imaging rig – client overview")
    sam = p.add_person("Sam (engineering)")
    jo = p.add_person("Jo (fabrication)")
    cli = p.add_person("Client")

    def box(text, x, y, size="M", **kw):
        return p.add_node("box", x, y, size, text=text, **kw).id

    brief = box("Client brief and site constraints", 500, 0, color="#DBEAFE",
                start=start, duration=2, people=[sam.id, cli.id], progress=100)
    spec = box("Determine the required specifications", 500, 200, people=[sam.id], duration=3)
    lights = box("Research lights", 0, 420, people=[sam.id], duration=3)
    lenses = box("Research camera lenses", 500, 420, people=[sam.id], duration=4)
    mounts = box("Design mounts that can be adjusted for the range of mandrels", 1000, 420,
                 people=[sam.id], duration=5, color="#FFEDD5")
    order_l = box("Order lights", 0, 640, "M", duration=10, people=[jo.id], color="#FEF9C3")
    order_c = box("Order camera and lenses", 500, 640, "M", duration=10, people=[jo.id], color="#FEF9C3")
    proto = box("Build some 3D printed prototypes", 1000, 640, people=[jo.id], duration=4)
    test = box("Test fit and image quality on a sample core", 500, 880, "W",
               people=[sam.id, jo.id], duration=3, color="#DCFCE7")
    review = box("Client review", 500, 1060, "S", people=[cli.id], duration=2, color="#DBEAFE")
    p.add_node("note", 1360, 180, text="Mandrel range still to be confirmed by the client "
               "(currently 38–85 mm).")

    for a, b in [(brief, spec), (spec, lights), (spec, lenses), (spec, mounts),
                 (lights, order_l), (lenses, order_c), (mounts, proto),
                 (order_l, test), (order_c, test), (proto, test), (test, review)]:
        p.add_edge(a, b)
    # feedback loop like the example sketch: review can send you back to the spec
    p.add_edge(review, spec, label="changes needed", style="around_r", dependency=False, color="#EA580C")
    p.auto_schedule(start)
    if showcase:
        _showcase(p, start)
    return p


def _showcase(p: Project, start: date):
    """Extra bits so the example shows off sections, due dates and a
    Gantt-only task (used for the README screenshots)."""
    by = {n.text: n.id for n in p.nodes.values()}
    cal = p.calendar()
    design = p.add_section("Design", "#2563EB")
    buy = p.add_section("Purchasing", "#CA8A04")
    build_ = p.add_section("Build and test", "#16A34A")
    hand = p.add_section("Handover", "#9333EA")
    p.place_tasks([by["Client brief and site constraints"], by["Determine the required specifications"],
                   by["Research lights"], by["Research camera lenses"],
                   by["Design mounts that can be adjusted for the range of mandrels"]], design.id, None)
    p.place_tasks([by["Order lights"], by["Order camera and lenses"]], buy.id, None)
    p.place_tasks([by["Build some 3D printed prototypes"],
                   by["Test fit and image quality on a sample core"]], build_.id, None)
    p.place_tasks([by["Client review"]], hand.id, None)
    manual = p.add_task("Write operating manual", section=hand.id, duration=3)
    p.add_edge(by["Client review"], manual.id)
    p.update_node(by["Order lights"], deadline=cal.end_date(start, 12))      # will be late
    p.update_node(by["Order camera and lenses"], deadline=cal.end_date(start, 20))
    p.set_settings(target_date=cal.end_date(start, 26).isoformat())
    p.auto_schedule()


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "camera_rig.flow")
    build(showcase=True).save(out)
    print("Wrote", out)
