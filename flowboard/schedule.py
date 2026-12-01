"""Scheduling logic for the Gantt view (pure Python, no Qt, easy to test).

Terminology
-----------
task        A flowchart box that is shown in the Gantt chart.
duration    Number of *working* days the task takes (minimum 1).
            Start and end dates are both inclusive, so a 1-day task
            starts and ends on the same day.
dependency  An arrow A -> B means "B can't start until A is finished".
calendar    Decides which days are working days (weekends and listed
            holidays can be skipped).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable


@dataclass
class Calendar:
    skip_weekends: bool = True
    holidays: set[date] = field(default_factory=set)

    def is_workday(self, d: date) -> bool:
        if self.skip_weekends and d.weekday() >= 5:  # 5 = Sat, 6 = Sun
            return False
        return d not in self.holidays

    def next_workday(self, d: date) -> date:
        """Return d itself if it is a working day, otherwise the next one."""
        for _ in range(3660):  # safety limit: 10 years of non-working days
            if self.is_workday(d):
                return d
            d += timedelta(days=1)
        return d

    def end_date(self, start: date, duration: int) -> date:
        """Last day (inclusive) of a task that starts on `start`."""
        d = self.next_workday(start)
        remaining = max(1, int(duration)) - 1
        while remaining > 0:
            d += timedelta(days=1)
            if self.is_workday(d):
                remaining -= 1
        return d

    def workdays_between(self, start: date, end: date) -> int:
        """Number of working days from start to end inclusive (minimum 1)."""
        if end < start:
            return 1
        count, d = 0, start
        while d <= end:
            if self.is_workday(d):
                count += 1
            d += timedelta(days=1)
        return max(1, count)

    def workdays_after(self, a: date, b: date) -> int:
        """Working days d with a < d <= b (0 if b <= a)."""
        count, d = 0, a + timedelta(days=1)
        while d <= b:
            if self.is_workday(d):
                count += 1
            d += timedelta(days=1)
        return count

    def prev_workday(self, d: date) -> date:
        """Return d itself if it is a working day, otherwise the one before."""
        for _ in range(3660):
            if self.is_workday(d):
                return d
            d -= timedelta(days=1)
        return d

    def start_for_end(self, end: date, duration: int) -> date:
        """Start date so a task of `duration` working days finishes on `end`
        (or the last working day before it).  Used to plan back from a due date."""
        d = self.prev_workday(end)
        remaining = max(1, int(duration)) - 1
        while remaining > 0:
            d -= timedelta(days=1)
            if self.is_workday(d):
                remaining -= 1
        return d

    def day_after(self, d: date) -> date:
        """First working day strictly after d."""
        return self.next_workday(d + timedelta(days=1))


# --------------------------------------------------------------------------
# Dependency graph helpers
# --------------------------------------------------------------------------

def task_dependencies(task_ids: Iterable[int],
                      edges: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """Reduce flowchart arrows to task -> task dependencies.

    Arrows may pass through boxes or notes that are not in the Gantt chart
    (e.g. A -> "Decision" note -> B).  Those are walked through so A -> B
    is still treated as a dependency.
    """
    tasks = set(task_ids)
    out: dict[int, list[int]] = {}
    for s, d in edges:
        out.setdefault(s, []).append(d)

    pairs: list[tuple[int, int]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for t in sorted(tasks):
        stack = list(out.get(t, []))
        visited: set[int] = set()
        while stack:
            n = stack.pop()
            if n in visited:
                continue
            visited.add(n)
            if n in tasks:
                if n != t and (t, n) not in seen_pairs:
                    seen_pairs.add((t, n))
                    pairs.append((t, n))
                continue  # stop at the first task on this path
            stack.extend(out.get(n, []))
    return pairs


def topo_order(task_ids: Iterable[int], deps: Iterable[tuple[int, int]],
               sort_key=None) -> tuple[list[int], list[tuple[int, int]]]:
    """Order tasks so every task comes after its predecessors.

    Ties are broken by `sort_key` (e.g. position on the board, top to bottom).
    Loops (A -> B -> A) can't be ordered; the arrows that close a loop are
    returned in the second list and should be ignored for scheduling.
    """
    ids = list(task_ids)
    key = sort_key or (lambda i: i)
    preds: dict[int, set[int]] = {i: set() for i in ids}
    for s, d in deps:
        if s in preds and d in preds and s != d:
            preds[d].add(s)

    order: list[int] = []
    ignored: list[tuple[int, int]] = []
    remaining = set(ids)
    while remaining:
        ready = [i for i in remaining if not (preds[i] & remaining)]
        if not ready:
            # Loop: break it at the "earliest" remaining task.
            pick = min(remaining, key=key)
            for p in sorted(preds[pick] & remaining):
                ignored.append((p, pick))
            preds[pick] -= remaining
            ready = [pick]
        nxt = min(ready, key=key)
        order.append(nxt)
        remaining.discard(nxt)
    return order, ignored


def auto_schedule(tasks: dict[int, tuple[date | None, int]],
                  deps: list[tuple[int, int]],
                  cal: Calendar,
                  default_start: date,
                  sort_key=None,
                  fill_unscheduled: bool = True) -> dict[int, date]:
    """Work out start dates so every task starts after its predecessors end.

    tasks:  {task_id: (start or None, duration)}
    Returns {task_id: new_start} for tasks whose start should change.

    Rules
    - A task never moves *earlier* (manual gaps, e.g. waiting on a client,
      are kept).  It is pushed later only if a predecessor ends on or after
      its start.
    - With fill_unscheduled=True, tasks with no start get one: the day after
      their latest predecessor, or `default_start` if they have none.
      With fill_unscheduled=False they are left alone, and unscheduled
      predecessors are ignored.
    """
    order, ignored = topo_order(tasks.keys(), deps, sort_key)
    ignored_set = set(ignored)
    preds: dict[int, list[int]] = {i: [] for i in tasks}
    for s, d in deps:
        if s in tasks and d in tasks and (s, d) not in ignored_set:
            preds[d].append(s)

    starts = {i: tasks[i][0] for i in tasks}
    changes: dict[int, date] = {}
    for t in order:
        start, duration = starts[t], tasks[t][1]
        pred_ends = [cal.end_date(starts[p], tasks[p][1])
                     for p in preds[t] if starts[p] is not None]
        earliest = cal.day_after(max(pred_ends)) if pred_ends else None

        if start is None:
            if not fill_unscheduled:
                continue
            new = earliest or cal.next_workday(default_start)
        elif earliest and start < earliest:
            new = earliest
        else:
            continue
        starts[t] = new
        changes[t] = new
    return changes


def conflicts(tasks: dict[int, tuple[date | None, int]],
              deps: list[tuple[int, int]], cal: Calendar) -> set[tuple[int, int]]:
    """Dependencies where the follower starts before the predecessor ends."""
    bad = set()
    for s, d in deps:
        if s not in tasks or d not in tasks:
            continue
        s_start, s_dur = tasks[s]
        d_start, _ = tasks[d]
        if s_start is None or d_start is None:
            continue
        if d_start <= cal.end_date(s_start, s_dur):
            bad.add((s, d))
    return bad
