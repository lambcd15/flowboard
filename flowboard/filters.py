"""Search and filter tasks, Planner-style (pure Python, no GUI).

A TaskFilter is a set of conditions; a task must meet all of them.  Within
one condition (e.g. People), matching ANY of the chosen values is enough,
as in Planner.  The same filter is applied to the Tasks page, the Gantt
chart (non-matching rows are hidden) and the flowchart (non-matching task
boxes fade back).

    f = TaskFilter(text="mount", statuses={"todo", "doing"})
    ids = f.apply(project)          # matching task ids, in Gantt order
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta

# Due-date windows, as in Planner's "Due" filter
DUE_WINDOWS = {
    "any": "Any time",
    "late": "Late (past due, not done)",
    "today": "Due today",
    "tomorrow": "Due tomorrow",
    "this_week": "Due this week",
    "next_week": "Due next week",
    "this_month": "Due this month",
    "will_miss": "Will finish after its due date",
    "none": "No due date",
}
NO_SECTION = -1       # "no section" in TaskFilter.sections
BACKLOG = -1          # "in no sprint" in TaskFilter.sprints
CURRENT_SPRINT = -2   # "whichever sprint is active" in TaskFilter.sprints
UNASSIGNED = -1       # "nobody" in TaskFilter.people


def week_bounds(today: date) -> tuple[date, date]:
    """Monday..Sunday of today's week."""
    mon = today - timedelta(days=today.weekday())
    return mon, mon + timedelta(days=6)


def due_bucket(due: date | None, done: bool, today: date) -> str:
    """Which board column a due date falls in (Planner's "Due" grouping)."""
    if due is None:
        return "none"
    if due < today and not done:
        return "late"
    if due == today:
        return "today"
    if due == today + timedelta(days=1):
        return "tomorrow"
    mon, sun = week_bounds(today)
    if due <= sun:
        return "this_week"
    if due <= sun + timedelta(days=7):
        return "next_week"
    return "later"


DUE_BUCKETS = {"late": "Late", "today": "Today", "tomorrow": "Tomorrow", "this_week": "This week",
               "next_week": "Next week", "later": "Later", "none": "No date"}


def bucket_date(bucket: str, today: date) -> date | None:
    """The due date a card gets when it's dropped in a Due column."""
    mon, sun = week_bounds(today)
    fri = mon + timedelta(days=4)
    return {"today": today,
            "tomorrow": today + timedelta(days=1),
            "this_week": max(today, fri) if today <= fri else sun,
            "next_week": fri + timedelta(days=7),
            "later": fri + timedelta(days=14),
            "none": None}.get(bucket, today)


@dataclass
class TaskFilter:
    text: str = ""                                   # words to find (all must appear)
    statuses: set = field(default_factory=set)       # {"todo", "doing", "done"}; empty = any
    priorities: set = field(default_factory=set)     # {"urgent", ...}; empty = any
    people: set = field(default_factory=set)         # person ids, UNASSIGNED; empty = anyone
    labels: set = field(default_factory=set)         # label names; empty = any
    sections: set = field(default_factory=set)       # section ids, NO_SECTION; empty = any
    sprints: set = field(default_factory=set)        # sprint ids, BACKLOG, CURRENT_SPRINT
    due: str = "any"                                 # see DUE_WINDOWS
    hide_done: bool = False

    def active(self) -> bool:
        return self != TaskFilter()

    def copy(self, **changes) -> "TaskFilter":
        return replace(self, **{k: (set(v) if isinstance(v, set) else v)
                                for k, v in {**self.__dict__, **changes}.items()})

    # ---------------------------------------------------------- matching
    def matches(self, project, n, today: date | None = None) -> bool:
        today = today or date.today()
        if self.hide_done and n.done:
            return False
        if self.statuses and n.status not in self.statuses:
            return False
        if self.priorities and n.priority not in self.priorities:
            return False
        if self.people:
            who = set(n.people) or {UNASSIGNED}
            if not who & self.people:
                return False
        if self.labels and not set(n.labels) & self.labels:
            return False
        if self.sections:
            sec = n.section if n.section in project.sections else NO_SECTION
            if sec not in self.sections:
                return False
        if self.sprints:
            sp = n.sprint if n.sprint in project.sprints else BACKLOG
            active = project.active_sprint()
            if not (sp in self.sprints or (CURRENT_SPRINT in self.sprints and active is not None
                                           and sp == active.id)):
                return False
        if self.due != "any" and not self._due_ok(project, n, today):
            return False
        if self.text.strip():
            hay = self.haystack(project, n)
            if not all(w in hay for w in self.text.lower().split()):
                return False
        return True

    def _due_ok(self, project, n, today) -> bool:
        d = n.deadline
        if self.due == "none":
            return d is None
        if self.due == "will_miss":
            s = project.slack(n.id)
            return s is not None and s < 0 and not n.done
        if d is None:
            return False
        if self.due == "late":
            return d < today and not n.done
        if self.due == "today":
            return d == today
        if self.due == "tomorrow":
            return d == today + timedelta(days=1)
        mon, sun = week_bounds(today)
        if self.due == "this_week":
            return mon <= d <= sun
        if self.due == "next_week":
            return sun < d <= sun + timedelta(days=7)
        if self.due == "this_month":
            return (d.year, d.month) == (today.year, today.month)
        return True

    @staticmethod
    def haystack(project, n) -> str:
        """Everything searchable about a task, lower case."""
        parts = [n.text, n.notes, f"#{n.id}", " ".join(n.labels),
                 " ".join(t for t, _ in n.checklist), " ".join(project.person_names(n.people))]
        if n.section in project.sections:
            parts.append(project.sections[n.section].name)
        if n.sprint in project.sprints:
            parts.append(project.sprints[n.sprint].name)
        return " ".join(parts).lower()

    def apply(self, project, today: date | None = None) -> list[int]:
        """Matching task ids, in the Gantt's order."""
        order = [i for i in _gantt_order(project)]
        return [i for i in order if self.matches(project, project.nodes[i], today)]

    # ------------------------------------------------------- description
    def describe(self, project) -> str:
        """A short summary for the filter button, e.g. "Urgent · Sam · Late"."""
        from .model import PRIORITIES, STATUSES
        bits = []
        bits += [STATUSES[s] for s in sorted(self.statuses)]
        bits += [PRIORITIES[p] for p in sorted(self.priorities)]
        bits += ["Unassigned" if i == UNASSIGNED else project.people[i].name
                 for i in sorted(self.people) if i == UNASSIGNED or i in project.people]
        bits += sorted(self.labels)
        bits += ["No section" if i == NO_SECTION else project.sections[i].name
                 for i in sorted(self.sections) if i == NO_SECTION or i in project.sections]
        bits += [{BACKLOG: "Backlog", CURRENT_SPRINT: "Current sprint"}.get(i)
                 or project.sprints[i].name
                 for i in sorted(self.sprints) if i < 0 or i in project.sprints]
        if self.due != "any":
            bits.append(DUE_WINDOWS[self.due])
        if self.hide_done:
            bits.append("hiding completed")
        return " · ".join(bits)


def _gantt_order(project) -> list[int]:
    groups = project.gantt_groups()
    out = list(groups.get(None, []))
    for sec in project.ordered_sections():
        out += groups.get(sec.id, [])
    seen = set(out)
    out += [n.id for n in project.nodes.values() if n.is_task and n.id not in seen]
    return out
