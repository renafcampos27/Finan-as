"""The story of a month: fair comparison, few facts, no invented ones."""

from __future__ import annotations

from datetime import date

from services.month_story import month_story, story_window


def test_a_running_month_is_compared_with_the_same_days() -> None:
    window = story_window(2026, 12, date(2026, 12, 25))
    assert (window.start, window.end) == (date(2026, 12, 1), date(2026, 12, 25))
    assert window.previous_end == date(2026, 11, 25) and window.partial


def test_a_finished_month_is_compared_with_the_whole_previous_one() -> None:
    window = story_window(2026, 2, date(2026, 12, 25))
    assert (window.end, window.previous_end) == (date(2026, 2, 28), date(2026, 1, 31))
    assert not window.partial


def test_a_longer_month_never_reads_past_the_end_of_the_shorter_one() -> None:
    window = story_window(2026, 3, date(2026, 3, 30))
    assert window.previous_end == date(2026, 2, 28) and window.partial


def test_a_future_month_starts_on_its_first_day() -> None:
    window = story_window(2027, 1, date(2026, 12, 25))
    assert window.start == window.end == date(2027, 1, 1)


def test_it_tells_the_total_the_biggest_rise_and_the_biggest_drop() -> None:
    facts = month_story(
        900, 1000, {"Casa": 500, "Lazer": 150, "Saúde": 250}, {"Casa": 700, "Lazer": 100, "Saúde": 200}
    )
    assert [(f.kind, f.amount, f.category) for f in facts] == [
        ("total_down", 100, ""),
        ("up", 50, "Lazer"),
        ("down", 200, "Casa"),
    ]


def test_small_differences_are_not_news() -> None:
    facts = month_story(1002, 1000, {"Casa": 1002}, {"Casa": 1000})
    assert [f.kind for f in facts] == ["total_same"]


def test_a_category_without_past_is_new_not_a_rise() -> None:
    facts = month_story(150, 100, {"Casa": 100, "Férias": 50}, {"Casa": 100})
    assert facts[1].kind == "new" and facts[1].category == "Férias"


def test_without_a_previous_month_it_only_says_where_most_went() -> None:
    facts = month_story(200, 0, {"Casa": 150, "Lazer": 50}, {})
    assert [(f.kind, f.category, f.share) for f in facts] == [("largest", "Casa", 0.75)]


def test_an_empty_month_has_no_story() -> None:
    assert month_story(0, 500, {}, {"Casa": 500}) == []
