"""Month arithmetic and calendar layout (pure Python, no GUI).

    month_bounds(d)         first and last day of d's month
    add_months(d, k)        the 1st of the month k months after d's
    month_grid(y, m)        six Monday-first weeks covering the month
    week_lanes(spans, w)    stack multi-day bars in one calendar week so
                            they don't overlap (like Outlook or Planner)
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta


def month_bounds(d: date) -> tuple[date, date]:
    first = d.replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return first, last


def add_months(d: date, k: int) -> date:
    """The first day of the month k months after d's month (k may be negative)."""
    m = d.year * 12 + (d.month - 1) + k
    return date(m // 12, m % 12 + 1, 1)


def month_grid(year: int, month: int) -> list[list[date]]:
    """Six weeks of seven days (Monday first) that cover the month."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    return [[start + timedelta(days=7 * w + d) for d in range(7)] for w in range(6)]


def week_lanes(spans, week: list[date]) -> list[tuple[int, int, int, int]]:
    """Lay out bars in one calendar week.

    spans: [(id, first_day, last_day), ...]  (inclusive dates)
    returns [(id, lane, first_col, last_col), ...] for the spans that touch
    this week; columns are 0..6, lanes count down from the top.  Longer bars
    and earlier starts get the upper lanes; each bar takes the first lane
    that is free across all its days.
    """
    wk0, wk6 = week[0], week[-1]
    touching = [(i, s, e) for i, s, e in spans if s <= wk6 and e >= wk0]
    touching.sort(key=lambda t: (max(t[1], wk0), -(min(t[2], wk6) - max(t[1], wk0)).days, t[0]))
    lanes: list[list[bool]] = []
    out = []
    for i, s, e in touching:
        c0 = (max(s, wk0) - wk0).days
        c1 = (min(e, wk6) - wk0).days
        for lane, used in enumerate(lanes):
            if not any(used[c0:c1 + 1]):
                break
        else:
            lanes.append([False] * 7)
            lane = len(lanes) - 1
        for c in range(c0, c1 + 1):
            lanes[lane][c] = True
        out.append((i, lane, c0, c1))
    return out
