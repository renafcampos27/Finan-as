"""What changed in a month, as at most three facts worth a sentence each.

Facts are returned as numbers, so the interface can hide amounts in privacy
mode instead of having to redact finished sentences.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from utils.helpers import safe_float

MIN_CHANGE = 5.0  # smaller differences are noise, not news


@dataclass(frozen=True, slots=True)
class StoryWindow:
    """Two stretches of the same length: this month's and the previous one's."""

    start: date
    end: date
    previous_start: date
    previous_end: date
    partial: bool  # the month is still running


@dataclass(frozen=True, slots=True)
class StoryFact:
    kind: str  # total_down | total_up | total_same | up | down | new | largest
    amount: float
    category: str = ""
    share: float = 0.0


def story_window(year: int, month: int, today: date) -> StoryWindow:
    start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])
    end = min(month_end, max(start, today))
    previous_last = start - timedelta(days=1)
    previous_start = previous_last.replace(day=1)
    partial = end < month_end
    previous_end = (
        previous_last.replace(day=min(end.day, previous_last.day))
        if partial
        else previous_last
    )
    return StoryWindow(start, end, previous_start, previous_end, partial)


def month_story(
    spent: float,
    previous_spent: float,
    categories: Mapping[str, float],
    previous_categories: Mapping[str, float],
) -> list[StoryFact]:
    now, before = abs(safe_float(spent)), abs(safe_float(previous_spent))
    if now <= 0:
        return []
    if before <= 0:
        name, value = max(
            categories.items(), key=lambda item: safe_float(item[1]), default=("", 0.0)
        )
        if safe_float(value) <= 0:
            return []
        return [StoryFact("largest", safe_float(value), name, safe_float(value) / now)]

    difference = round(now - before, 2)
    if abs(difference) < MIN_CHANGE:
        facts = [StoryFact("total_same", now)]
    else:
        facts = [
            StoryFact("total_up" if difference > 0 else "total_down", abs(difference))
        ]
    changes = _changes(categories, previous_categories)
    rises = [change for change in changes if change[1] >= MIN_CHANGE]
    drops = [change for change in changes if change[1] <= -MIN_CHANGE]
    if rises:
        name, value = max(rises, key=lambda change: change[1])
        is_new = safe_float(previous_categories.get(name)) <= 0
        facts.append(StoryFact("new" if is_new else "up", value, name))
    if drops:
        name, value = min(drops, key=lambda change: change[1])
        facts.append(StoryFact("down", -value, name))
    return facts


def _changes(
    now: Mapping[str, float], before: Mapping[str, float]
) -> list[tuple[str, float]]:
    names: Iterable[str] = sorted({*now, *before})
    return [
        (name, round(safe_float(now.get(name)) - safe_float(before.get(name)), 2))
        for name in names
    ]
